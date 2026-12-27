# Host LoreGraph for a team

For a new single-repository installation, follow [Deploy with Terraform](terraform.md) or [set up an existing host manually](deploy.md). This guide covers running the service directly from a checkout, serving several projects and connecting invited teammates.

## Share a repository graph with invited teammates

The operator controls access to each repository graph. Run the service and its
workers on the trusted host with Neo4j credentials. Teammates sign in using
their work identity. Coding tools connect either by asking them to approve
the tool in the browser (OAuth) or with a personal token.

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

Browser sessions last 12 hours. Personal tokens expire after 90 days unless
you choose 30 days, 1 year, or no expiration when you create one. Name a token
when you create it, or use **Rename** on the account page later. The new token
is shown once; reloading that page does not create another one.
The account page shows the email you were invited with. For each token it shows
the first six characters, when it was created, when an agent last used it
(recorded at most once an hour), and when it expires. Tokens that expire within
two weeks are highlighted. Older tokens show only their expiry until an agent
uses them again, because their creation dates were not recorded.
Tokens issued before prefixes were stored can still be named and revoked.
Their prefixes are unavailable because LoreGraph stored only their hashes.
Agents connected with OAuth appear under **Connected apps** with the date they
were connected and when they were last used. Their access lasts one hour and
renews automatically; each renewal replaces the previous refresh token.
**Disconnect** stops an app at once.
People can revoke their own tokens on `/auth`. The account page confirms each
rename, revocation, and sign-out. A browser that reaches the service at an
address other than `LOREGRAPH_PUBLIC_URL` gets a page linking to the public
address; API clients still get a JSON error. Run
`uv run loregraph auth revoke ana@example.com` on the host to disable the
invitation and revoke all sessions, tokens, and connected apps. Use the address on the
original invitation if their email changed. Their saved attribution uses a
stable actor ID.

### Host several projects on one service

Run the CLI on the trusted host with Docker Compose installed. Give each
repository a name using lowercase letters, digits and hyphens between words.
Run these commands from the same directory. Ana will have access to billing only.

```sh
uv run loregraph project create billing
uv run loregraph project create platform
uv run loregraph project list
uv run loregraph project invite billing ana@example.com
```

Each `create` starts a separate Neo4j Community container with a persistent
volume and two loopback ports, generates a password and initializes the schema.
It saves the connection settings in a private file next to `.local/projects.toml`.
Keep these files out of version control and back them up. Keep `LOREGRAPH_NEO4J_*`
out of the host process environment so those variables cannot override a project's
settings. To use another manifest, pass `--projects /etc/loregraph/projects.toml`
to each command. The manifest uses paths relative to its own directory:

```toml
[projects]
billing = "billing.env"
platform = "platform.env"
```

To bring an existing database onto the host, use its [Neo4j environment file](database.md#configuration):

```sh
uv run loregraph project create catalog --env-file /etc/loregraph/catalog.env
```

This skips Docker, checks that the database belongs to no other project in
the manifest and initializes any missing schema. Existing learnings,
invitations and personal tokens remain in place. All configured databases
must be reachable when adding a project.

Put the public URL and OIDC settings from the single-project example in
`/etc/loregraph/host.env`. Register one callback URL per project with your
identity provider, for example `https://loregraph.example.com/projects/billing/auth/callback`.
Forward the full request path through your HTTPS proxy. Start the service
with the same manifest and restart it after adding projects:

```sh
LOREGRAPH_ENV_FILE=/etc/loregraph/host.env uv run --extra web loregraph auth serve --projects .local/projects.toml
```

When moving from a single project, update agents from `/mcp/` to
`/projects/<name>/mcp/`. Invitations take effect without a restart.
Use the project's environment file for maintenance and revocation, for example
`LOREGRAPH_ENV_FILE=.local/billing.env uv run loregraph auth revoke ana@example.com`.

`create` prints commands for optional workers. Run each in a separate process
with that project's settings. Each worker processes only its database's queue.

```sh
LOREGRAPH_ENV_FILE=.local/billing.env uv run loregraph worker
LOREGRAPH_ENV_FILE=.local/billing.env uv run loregraph consolidation worker
```

### Connect an agent to a hosted project

Add a remote MCP server in the agent's **repository-scoped** configuration.
The project's account page, for example
`https://loregraph.example.com/projects/billing/auth`, shows its URL.

| Setting | Billing example |
| --- | --- |
| Transport | Streamable HTTP |
| URL | `https://loregraph.example.com/projects/billing/mcp/` |

Agents that can sign in to remote MCP servers with OAuth need nothing else. When they first connect, they open the browser on a
LoreGraph page that names the app and the address it returns to. Sign in if
asked, then choose **Connect**. If that address is not on your own computer, the
page warns you to connect only an app you started yourself, because any app can
register under any name.

The account page also shows copyable setup steps for Claude Code, Codex and
OpenCode, with the project's URL filled in and the matching skill installation command.

After connecting, each teammate can run `loregraph setup-agent codex` (or
`claude` or `opencode`) on their own machine to [install the skill and instructions](agents.md#install-the-skill-and-instructions).
This step needs no local database or server credentials.

For an agent without OAuth support, create a personal token on the account
page and send it in the `Authorization` header as `Bearer <billing-personal-token>`.
Keep the token in the agent's secret or environment settings.

In the platform repository, configure `/projects/platform/mcp/` and connect it
the same way. The connection selects the graph for every tool call. Sign-in,
invitations, connected apps, and tokens apply to each project independently.
Agents find the OAuth endpoints through documents under `/.well-known/` at the
root of the host, so the reverse proxy must forward those paths too.

If you use the optional LoreGraph CLI or stdio proxy, set `LOREGRAPH_SHARED_URL`
to the project base, such as `https://loregraph.example.com/projects/billing`,
and `LOREGRAPH_PERSONAL_TOKEN` to its token. For a host started without
`--projects`, the account page is `/auth` and the MCP endpoint is `/mcp/`.
