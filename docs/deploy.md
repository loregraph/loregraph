# Deploy LoreGraph on one host

Use this setup to give teammates a browser and MCP access to one repository graph. Docker Compose runs Neo4j and the authenticated LoreGraph service, including the explorer. A reverse proxy on the host handles HTTPS. Teammates need a browser, an invitation and an MCP client. Optional model workers run separately on the host.

For a personal graph, use [Getting started](getting-started.md). To serve several repositories on one domain, use the [multi-project host](hosting.md#host-several-projects-on-one-service).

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

## 3. Run optional model workers

The web service supports saving explicit guidance, recall and human review on its own. To process submitted excerpts or generate consolidation proposals, install uv and sign in to the Codex CLI as the account that will run the workers on the host. From this checkout, run each command as a separate long-running process under your service manager.

```sh
uv run --locked loregraph worker
uv run --locked loregraph consolidation worker
```

Both workers read the same `.env` and reach Neo4j through its loopback Bolt port. They send selected context to the configured Codex provider. To schedule consolidation, set `LOREGRAPH_CONSOLIDATION_SCHEDULE="0 3 * * *"` in `.env` for a daily scan at 03:00 UTC and restart the consolidation worker. [Worker behavior and retries](review.md)

## Restart and update

The `neo4j_data` volume holds rules, evidence, invitations and token records. The `embedding_cache` volume holds the model downloaded on first use. Both services restart unless explicitly stopped. Keep the same checkout directory or Compose project name to reuse its volumes.

Use `docker compose stop` to pause and `docker compose up -d --wait` to resume. Back up Neo4j and the private configuration before an upgrade. Check out the desired revision, rerun `docker compose up -d --build --wait`, then repeat the doctor and signed-in client checks. Restart any host workers from that revision. The `--volumes` option to `docker compose down` deletes the stored graph.
