# LoreGraph documentation

Retrieval benchmarks: [LoCoMo](../benchmarks/locomo.md) · [Known-file recall](../benchmarks/known-file-recall.md)

## Install LoreGraph

Use the setup guide from the same revision you plan to install. For a shared
graph, use Terraform to create a cloud VM. If you already have an EC2 instance
or Linux server, you can set it up by hand with Docker Compose. For a graph you
use yourself, run it on your laptop.

Extraction turns submitted feedback into draft rules. Consolidation compares
accepted rules and suggests changes when they overlap or conflict. Follow the
worker steps below to run both and review their proposals in the explorer.

### Deploy a shared graph with Terraform

1. On the machine that will run Terraform, install Git, Make, Terraform,
   OpenSSH, OpenSSL and Docker with Compose v2 and Buildx. Clone LoreGraph and
   sign in to your AWS, Google Cloud or Azure account. Choose the cloud region,
   SSH key and IP range allowed to reach the VM. [Provider setup](terraform.md#1-choose-the-account-and-supply-sign-in-settings)
2. Choose a hostname and create an OpenID Connect client with
   `https://YOUR-HOSTNAME/auth/callback` as its redirect URL.
3. Generate `host.env` from the checkout. For AWS with Secrets Manager, run
   `sh deploy/terraform/configure.sh deploy/terraform/aws --secrets-manager`.
   Fill in the HTTPS URL, identity provider settings and the ARN of a JSON
   secret with the database password, OIDC client secret and session key. For
   file-based credentials, use your provider's directory and omit
   `--secrets-manager`, then fill in the HTTPS URL, issuer, client ID and
   client secret in `host.env`. [Credential setup](terraform.md#aws-secrets-manager)
4. To start both workers on the first deploy, add `LOREGRAPH_OPENAI_API_KEY` to
   your AWS secret. Terraform includes the workers automatically. For file-based
   credentials, set the key in `host.env` and append `:deploy/compose.openai.yaml`
   to `COMPOSE_FILE`. [Worker settings](terraform.md#add-extraction-and-consolidation)
5. Run `make deploy CLOUD=aws` with your chosen provider (`aws`, `gcp` or
   `azure`) and review the plan. One apply creates the VM and starts LoreGraph,
   Neo4j, Caddy and the two configured workers.
6. Point DNS at the public IP from Terraform. Invite your first teammate from
   the machine running Terraform. Have them open `/auth` on your hostname, sign
   in and use the MCP URL shown on the account page. Check that `extraction`
   and `consolidation` are running. [DNS setup](terraform.md#2-apply-and-connect-dns) · [Invitation and worker checks](terraform.md#3-invite-the-first-user-and-verify-the-deployment)

You can also [use Terraform to deploy to a VM you already manage](terraform.md#use-another-cloud-or-an-existing-vm).

### Set up an existing EC2 instance or Linux server by hand

1. On the server, install Git, OpenSSL and Docker with Compose v2. Point DNS at
   the server and make ports 80 and 443 reachable for Caddy. Register
   `https://YOUR-HOSTNAME/auth/callback` with your identity provider.
2. Clone LoreGraph on the server, enter the checkout and run
   `sh deploy/configure.sh`. Fill in the hostname and sign-in settings in the
   private `.env`. The script generates the database password and session key.
3. In `.env`, append `:deploy/compose.openai.yaml` to `COMPOSE_FILE` and set
   `LOREGRAPH_OPENAI_API_KEY` to an OpenAI project API key. This enables both
   workers.
4. Run `docker compose up -d --build --wait` on the server. This starts
   LoreGraph, Neo4j, Caddy and both workers. Run
   `docker compose ps extraction consolidation` to check the worker containers.
5. Run `docker compose exec web loregraph auth invite you@example.com`. Open
   `/auth` on your hostname, sign in and connect your agent with the MCP URL
   shown there. [Manual setup and existing HTTPS proxies](deploy.md)

### Run a personal graph on your laptop

1. Install Git, Make, uv and Docker with Compose v2. Start Docker, clone
   LoreGraph and enter the checkout.
2. Run `make up`. It installs LoreGraph locally, starts Neo4j in Docker and
   initializes an empty graph. Wait for `OK: LoreGraph is reachable.`
3. Install the Codex CLI and sign in with `codex login`. In separate terminals
   from the checkout, run `uv run loregraph worker` for extraction and
   `uv run loregraph consolidation worker` for consolidation. Leave both
   running. [Local workers and the OpenAI API option](getting-started.md#5-run-extraction-and-consolidation)
4. Connect Codex or Claude Code to the graph for the repository you work in.
   To browse it locally, install Node.js, run `make explorer` and open
   `http://127.0.0.1:8502`. [Connect an agent](agents.md) · [Local setup and first recall](getting-started.md#1-start-a-local-graph)

## Try the demo or join a hosted graph

- **Try the demo.** With Git, Make and Docker Compose installed, clone LoreGraph,
  enter the checkout and run `make demo`. Open the review queue and try
  accepting the sample merge. [Demo walkthrough](getting-started.md#try-the-review-queue)
- **Join a hosted graph.** Ask the operator for an invitation and the account
  URL. Sign in and copy the MCP URL into your agent. Use OAuth if your agent
  supports it, or create a personal token on the account page. [Hosted client setup](hosting.md#connect-an-agent-to-a-hosted-project)

## Other guides

| What do you want to do? | Start here |
| --- | --- |
| Recover a team's graph on a fresh host | [Back up and restore the deployment](backup.md) |
| Serve several repository graphs from one domain | [Configure a multi-project host](hosting.md#host-several-projects-on-one-service) |
| Install from a Python wheel and use an initialized database | [Install the CLI and explorer from a wheel](explorer.md#install-from-a-wheel) |
| Connect Codex or Claude Code locally, or import past feedback | [Agent setup](agents.md) |
| Define scope, save an exception or explain a recall result | [Save and recall guidance](learnings.md) |
| Read the evidence or browse the graph | [Learning explorer](explorer.md) |
| Review suggested rules, merge duplicates or schedule consolidation | [Extraction and consolidation](review.md) |
| Configure Neo4j or give another repository its own database | [Database setup](database.md) |
| Work on LoreGraph itself | [Development](development.md) · [Contributing](../CONTRIBUTING.md) |
