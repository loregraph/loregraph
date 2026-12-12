# Deploy LoreGraph on one host

Use this setup to give teammates a browser and MCP access to one repository graph. Docker Compose runs Neo4j and the authenticated LoreGraph service, including the explorer. A reverse proxy on the host handles HTTPS. Teammates need a browser, an invitation and an MCP client. Optional extraction and consolidation workers run in their own containers.

To provision the host, install the app and set up HTTPS in one apply, use [Deploy with Terraform](terraform.md). For a personal graph, use [Getting started](getting-started.md). To serve several repositories on one domain, use the [multi-project host](hosting.md#host-several-projects-on-one-service).

## 1. Configure the host and identity provider

On a Linux host with Git and Docker Compose v2, point a DNS name at the host and configure your HTTPS reverse proxy. For example, this Caddy site forwards requests to the loopback port published by Compose and preserves the public Host header.

```caddyfile
loregraph.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Register `https://loregraph.example.com/auth/callback` with your OpenID Connect provider. Replace the example domain with yours everywhere. Clone LoreGraph and create a private configuration file in the new checkout.

```sh
git clone https://github.com/agustincosta/loregraph.git
cd loregraph
install -m 600 .env.example .env
```

In `.env`, replace the example database password **before first startup**. Generate independent values for that password and the session key with two runs of `openssl rand -hex 32`. Add the following settings with your own values. Compose reads `COMPOSE_FILE` on subsequent commands in this directory.

```dotenv
COMPOSE_FILE=compose.yaml:deploy/compose.team.yaml
LOREGRAPH_PUBLIC_URL=https://loregraph.example.com
LOREGRAPH_OIDC_ISSUER=https://accounts.google.com
LOREGRAPH_OIDC_CLIENT_ID=your-client-id
LOREGRAPH_OIDC_CLIENT_SECRET=your-client-secret
LOREGRAPH_SESSION_KEY=your-generated-session-key
```

To restrict Google Workspace accounts to an organization, also set `LOREGRAPH_OIDC_HOSTED_DOMAIN`. Each person still needs an invitation.

## 2. Start the services and check the result

```sh
docker compose up -d --build --wait
docker compose exec web loregraph doctor
docker compose exec web loregraph auth invite ana@example.com
```

The first command builds the application image from this checkout, starts Neo4j, initializes the schema and waits for the account page. The second should print `OK: LoreGraph is reachable.` If startup fails, run `docker compose ps -a` and `docker compose logs --tail=80 web neo4j`.

Open `https://loregraph.example.com/auth` through the proxy. Sign in as an invited user and create a personal token. The account page shows the MCP URL. Connect your agent and try an authenticated recall. [Hosted client setup](hosting.md#connect-an-agent-to-a-hosted-project)

## 3. Enable OpenAI workers

The web service can save explicit rules, recall guidance and review changes on its own. To generate proposals automatically, add the worker Compose file to `COMPOSE_FILE` in the host’s private `.env` and set an OpenAI project API key. If Codex workers already serve this graph, stop them before starting the new workers. Both sets would otherwise claim jobs from the same queues.

```dotenv
COMPOSE_FILE=compose.yaml:deploy/compose.team.yaml:deploy/compose.openai.yaml
LOREGRAPH_OPENAI_API_KEY=your-openai-project-key
# Optional model override. The default is gpt-6.2-sol.
# LOREGRAPH_OPENAI_MODEL=gpt-6.2-sol
# Optional daily consolidation at 03:00 UTC. Omit to scan continuously.
# LOREGRAPH_CONSOLIDATION_SCHEDULE="0 3 * * *"
```

```sh
docker compose up -d --build --wait
docker compose ps extraction consolidation
docker compose logs --tail=30 extraction consolidation
```

Only the two workers receive the key. They call the OpenAI Responses API with selected repository evidence and request structured JSON with response storage disabled. API usage is billed to the configured OpenAI project. Teammates connect to LoreGraph over MCP using their personal LoreGraph tokens. The host and workers can run without a Codex installation or login.

Submit an excerpt through MCP with `propose`, then use `job_inspect` and `proposal_list` to see the result. The consolidation worker scans accepted rules and queues suggested changes for review. After changing the model, key, or schedule, run `docker compose up -d extraction consolidation` to apply the settings. [Worker behavior and retries](review.md)

To verify consolidation, use `consolidation_scan` on a graph with two related accepted rules. If it returns a comparison ID, use `consolidation_inspect` with that ID after the worker runs. A proposed merge should show `status=completed`, `review_status=pending` and supporting quotes from both rules. A failed comparison records the reason in `error`.

## Restart and update

The `neo4j_data` volume holds rules, evidence, invitations and token records. The `embedding_cache` volume holds the model downloaded on first use. Services restart unless explicitly stopped. Keep the same checkout directory or Compose project name to reuse its volumes.

Use `docker compose stop` to pause and `docker compose up -d --wait` to resume. Before an upgrade, [back up the graph and host configuration](backup.md). Check out the desired revision, rerun `docker compose up -d --build --wait`, then repeat the doctor and signed-in client checks. The `--volumes` option to `docker compose down` deletes the stored graph.
