# Host LoreGraph for a team

For a new single-repository installation, follow [Deploy with Terraform](terraform.md) or [set up an existing host manually](deploy.md). This guide covers running the service directly from a checkout, serving several projects and connecting invited teammates.

## Share a repository graph with invited teammates

The operator controls access to each repository graph. Run the service and its
workers on the trusted host with Neo4j credentials. Teammates sign in using
their work identity and connect coding tools with personal tokens.

Register the service's callback URL with your OpenID Connect provider. For
example, use `https://loregraph.example.com/auth/callback` for a service at
that origin. Set these values in the trusted host's environment file.

```dotenv
LOREGRAPH_PUBLIC_URL=https://loregraph.example.com
LOREGRAPH_OIDC_ISSUER=https://accounts.google.com
LOREGRAPH_OIDC_CLIENT_ID=your-client-id
LOREGRAPH_OIDC_CLIENT_SECRET=your-client-secret
LOREGRAPH_SESSION_KEY=your-generated-state-key
```

Generate the state key with `openssl rand -hex 32`. For Google Workspace, use
an internal OAuth application. Set `LOREGRAPH_OIDC_HOSTED_DOMAIN` to enforce
the provider's signed hosted-domain claim as well as the invitation.

Terminate HTTPS in a reverse proxy on the trusted host, forward requests to
`127.0.0.1:8000`, and preserve the public Host and Authorization headers.
Start the service and invite a teammate from that host.

```sh
uv run loregraph schema init
uv run loregraph auth invite ana@example.com
uv run --extra web loregraph auth serve
```

Send each invited person the service's `/auth` URL. After signing in, they
can create a personal token on that page. Put these settings in their private
LoreGraph environment file and restart any running MCP client.

```dotenv
LOREGRAPH_SHARED_URL=https://loregraph.example.com
LOREGRAPH_PERSONAL_TOKEN=token-from-the-account-page
```

The same CLI and stdio MCP commands use the shared service when these settings
are present. Codex hooks use the same environment selected by
`loregraph codex --env-file`. Run `uv run loregraph doctor` to check access.
In shared mode, imports queue extraction for the host’s worker. Docker deployments
can [enable OpenAI workers](deploy.md#3-enable-openai-workers). For workers run
from a checkout, set `LOREGRAPH_ANALYSIS_PROVIDER=openai` and
`LOREGRAPH_OPENAI_API_KEY` in the worker’s private repository environment file.
Run `loregraph worker` and `loregraph consolidation worker` as separate processes.
Schema setup, module changes, direct processing, and index rebuilding are
host maintenance commands.

Browser sessions last 12 hours and personal tokens expire after 90 days.
People can revoke their own tokens on `/auth`. Run
`uv run loregraph auth revoke ana@example.com` on the host to disable the
invitation and revoke all sessions and tokens. Use the address on the
original invitation if their email changed. Their saved attribution uses a
stable actor ID.

### Host several projects on one service

Give each repository a database and a project name such as `billing` or
`platform`. An existing repository database can be mounted directly, including
its saved memories, invitations, and personal tokens. When moving a
single-project deployment to this mode, update its agents from `/mcp/` to
`/projects/<name>/mcp/`.

1. Put the public URL and OIDC settings from the single-project example in
   `/etc/loregraph/host.env`. Register one callback URL per project with your
   identity provider, for example
   `https://loregraph.example.com/projects/billing/auth/callback` and
   `https://loregraph.example.com/projects/platform/auth/callback`.
2. Create `billing.env` and `platform.env` next to `host.env`. In each file,
   set `LOREGRAPH_NEO4J_URI`, `LOREGRAPH_NEO4J_DATABASE`,
   `LOREGRAPH_NEO4J_USERNAME`, and `LOREGRAPH_NEO4J_PASSWORD` for that project's
   database. Keep these settings out of the service's process environment,
   where they would override values in both files.
3. Create `/etc/loregraph/projects.toml`. Names use lowercase letters, digits,
   and hyphens between words. Paths are relative to the manifest.

   ```toml
   [projects]
   billing = "billing.env"
   platform = "platform.env"
   ```

4. Initialize each database and invite people to the projects they use.
   These commands invite Ana to billing only.

   ```sh
   LOREGRAPH_ENV_FILE=/etc/loregraph/billing.env uv run loregraph schema init
   LOREGRAPH_ENV_FILE=/etc/loregraph/platform.env uv run loregraph schema init
   LOREGRAPH_ENV_FILE=/etc/loregraph/billing.env uv run loregraph auth invite ana@example.com
   ```

5. Start one web service behind your HTTPS proxy. Forward the full request
   path, including `/projects/<name>`. Restart the service after changing the
   manifest. Startup checks that every project points to a different database.

   ```sh
   LOREGRAPH_ENV_FILE=/etc/loregraph/host.env uv run --extra web loregraph auth serve --projects /etc/loregraph/projects.toml
   ```

Use the same project environment file for maintenance, revocation, and both
workers. For example, run the billing extraction worker with
`LOREGRAPH_ENV_FILE=/etc/loregraph/billing.env uv run loregraph worker`. Run
`loregraph consolidation worker` with that file for billing consolidation.
Each worker processes its own database's queue.

### Connect an agent to a hosted project

Open the project's account page, for example
`https://loregraph.example.com/projects/billing/auth`. Sign in and create a
personal token. The page shows the MCP URL that goes with the token. Add a
remote MCP server in the agent's **repository-scoped** configuration.

| Setting | Billing example |
| --- | --- |
| Transport | Streamable HTTP |
| URL | `https://loregraph.example.com/projects/billing/mcp/` |
| Authorization header | `Bearer <billing-personal-token>` |

Keep the token in the agent's secret or environment settings. In the platform
repository, configure `/projects/platform/mcp/` and a token from the platform
account page. The connection selects the graph for every tool call. Sign-in,
invitations, and token revocation apply to each project independently.

If you use the optional LoreGraph CLI or stdio proxy, set `LOREGRAPH_SHARED_URL`
to the project base, such as `https://loregraph.example.com/projects/billing`,
and `LOREGRAPH_PERSONAL_TOKEN` to its token. For a host started without
`--projects`, the account page is `/auth` and the MCP endpoint is `/mcp/`.
