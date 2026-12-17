# Deploy LoreGraph manually on one host

Use this setup to give teammates browser and MCP access to one repository graph. Run the commands on a Linux host you already have. Docker Compose starts Neo4j, the authenticated LoreGraph service and Caddy in one command. Caddy obtains and renews the HTTPS certificate. [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https)

For the main deployment path, use [Terraform](terraform.md) to provision and deploy to a cloud VM. Use this guide when setting up an existing EC2 instance or Linux server by hand. For a personal graph, use [Getting started](getting-started.md). To serve several repositories on one domain, use the [multi-project host](hosting.md#host-several-projects-on-one-service).

## What runs on the host

Docker Compose runs LoreGraph (`web`), Neo4j (`neo4j`) and Caddy (`proxy`) in
separate containers on one host. When you enable OpenAI workers, `extraction`
and `consolidation` each get their own long-running container on that same
host. Both start after `web` is healthy and use its Neo4j database and embedding
cache. [Container roles](terraform.md#what-runs-on-the-vm)

## 1. Configure the host and identity provider

On the host, install Git, OpenSSL and Docker with Compose v2. Point a DNS name at the host and allow inbound TCP 80 and 443 for Caddy. Any AAAA record for that name must also reach the host. If the host already has an HTTPS proxy or uses private ingress, see [Use an existing HTTPS proxy](#use-an-existing-https-proxy).

Register `https://loregraph.example.com/auth/callback` with your OpenID Connect provider, using your own domain. Clone the LoreGraph revision you want to deploy on the server and run the setup script from that checkout.

```sh
sh deploy/configure.sh
```

The script creates a private `.env` with a generated database password and session key. Open it in an editor and fill in these settings. Keep the generated values for future starts and backups.

```dotenv
LOREGRAPH_PUBLIC_URL=https://loregraph.example.com
LOREGRAPH_OIDC_ISSUER=https://accounts.google.com
LOREGRAPH_OIDC_CLIENT_ID=your-client-id
LOREGRAPH_OIDC_CLIENT_SECRET=your-client-secret
```

To restrict Google Workspace accounts to an organization, also set `LOREGRAPH_OIDC_HOSTED_DOMAIN`. Each person still needs an invitation.

To start extraction and consolidation on the first deploy, [add the worker settings](#3-enable-openai-workers) to `.env` before starting Compose.

## 2. Start the services and check the result

```sh
docker compose up -d --build --wait
docker compose exec web loregraph auth invite ana@example.com
```

The first command builds the application image from this checkout, starts Neo4j, initializes the schema and waits for the web app. Caddy serves the app over HTTPS once it obtains the certificate. The second command invites your first teammate. To check the database connection, run `docker compose exec web loregraph doctor`. If startup or HTTPS fails, run `docker compose ps -a` and `docker compose logs --tail=80 web neo4j proxy`.

Open `https://loregraph.example.com/auth` through the proxy and sign in as an invited user. The account page shows the MCP URL. Agents that support OAuth open the browser to ask for approval when they connect; for other agents, create a personal token, which is shown once. The account and sign-in pages follow the browser’s light or dark appearance, including when the explorer bundle is unavailable. Connect your agent and try an authenticated recall. [Hosted client setup](hosting.md#connect-an-agent-to-a-hosted-project)

## 3. Enable OpenAI workers

The web service can save explicit rules, recall guidance and review changes on its own. To generate proposals automatically, add the worker Compose file to `COMPOSE_FILE` in the host’s private `.env` and set an OpenAI project API key. If Codex workers already serve this graph, stop them before starting the new workers. Both sets would otherwise claim jobs from the same queues.

```dotenv
COMPOSE_FILE=compose.yaml:deploy/compose.team.yaml:deploy/compose.https.yaml:deploy/compose.openai.yaml
LOREGRAPH_OPENAI_API_KEY=your-openai-project-key
# Optional model override. The default is gpt-6.2-sol.
# LOREGRAPH_OPENAI_MODEL=gpt-6.2-sol
# Optional daily consolidation at 03:00 UTC. Omit to scan continuously.
# LOREGRAPH_CONSOLIDATION_SCHEDULE="0 3 * * *"
```

If you use your own proxy, keep `deploy/compose.https.yaml` out of `COMPOSE_FILE`.

```sh
docker compose up -d --build --wait
docker compose ps extraction consolidation
docker compose logs --tail=30 extraction consolidation
```

Only the two workers receive the key. They call the OpenAI Responses API with selected repository evidence and request structured JSON with response storage disabled. API usage is billed to the configured OpenAI project. Teammates connect to LoreGraph over MCP with OAuth or their personal LoreGraph tokens. The host and workers can run without a Codex installation or login.

Submit an excerpt through MCP with `propose`, then use `job_inspect` and `proposal_list` to see the result. The consolidation worker scans accepted rules and queues suggested changes for review. After changing the model, key, or schedule, run `docker compose up -d extraction consolidation` to apply the settings. [Worker behavior and retries](review.md)

To verify consolidation, use `consolidation_scan` on a graph with two related accepted rules. If it returns a comparison ID, use `consolidation_inspect` with that ID after the worker runs. A proposed merge should show `status=completed`, `review_status=pending` and supporting quotes from both rules. A failed comparison records the reason in `error`.

## Restart and update

The `neo4j_data` volume holds rules, evidence, invitations and token records. The `embedding_cache` volume holds the model downloaded on first use. Services restart unless explicitly stopped. Keep the same checkout directory or Compose project name to reuse its volumes.

Use `docker compose stop` to pause and `docker compose up -d --wait` to resume. Before an upgrade, [back up the graph and host configuration](backup.md). Check out the desired revision, rerun `docker compose up -d --build --wait`, then repeat the doctor and signed-in client checks. The `--volumes` option to `docker compose down` deletes the stored graph.

## Use an existing HTTPS proxy

If you already have an HTTPS proxy on the host, remove `:deploy/compose.https.yaml` from `COMPOSE_FILE` before starting Compose. Configure the proxy to serve `LOREGRAPH_PUBLIC_URL` and forward requests to `127.0.0.1:8000` with the original Host and Authorization headers. For a private deployment, use an HTTPS origin your teammates and agents can reach through your private network. To diagnose startup with your own proxy, check `docker compose logs --tail=80 web neo4j` and your proxy logs.
