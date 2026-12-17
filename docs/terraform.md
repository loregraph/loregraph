# Deploy LoreGraph with Terraform

Terraform is the main deployment path for a shared LoreGraph instance. One apply provisions a VM and starts LoreGraph, Neo4j and HTTPS. For an EC2 instance or Linux server you manage by hand, use the [manual Compose setup](deploy.md).

Give your agent this instruction, along with the cloud account and region it may use.

> Follow docs/terraform.md to deploy this checkout for one repository. Use my chosen cloud and hostname. Show me the infrastructure plan, deploy it, invite my email and verify the HTTPS account page. On AWS, use my Secrets Manager ARN if I supply one.

Pick [AWS](../deploy/terraform/aws), [Google Cloud](../deploy/terraform/gcp) or [Azure](../deploy/terraform/azure). Each example provisions a dedicated Ubuntu VM with 2 vCPUs, 8 GB of memory, a 40 GB boot disk, a static public IPv4 address and firewall rules. Only ports 80 and 443 are open to everyone. SSH is restricted to the CIDR you supply. For another provider or an existing VM, [use the same host module](#use-another-cloud-or-an-existing-vm).

The agent needs a checkout, Terraform 1.7 or later in the 1.x series, OpenSSH, OpenSSL, and the Docker CLI with Compose v2 and Buildx on Linux or macOS. It builds the app on the VM using Docker over SSH. The VM needs outbound internet for packages, images and the embedding model. [How Docker connects over SSH](https://docs.docker.com/engine/security/protect-access/)

## What runs on the VM

Docker Compose runs each service in its own container on the same VM. The
standard deployment starts three containers and adds two when you enable the
workers.

| Container | What it runs |
| --- | --- |
| `proxy` | Caddy, which serves HTTPS and forwards requests to `web`. |
| `web` | The LoreGraph explorer, sign-in pages and MCP endpoint. It initializes the database schema at startup. |
| `neo4j` | The repository’s graph and work queues, stored in a persistent Docker volume. |
| `extraction` | `loregraph worker`, which processes queued feedback into draft rules. |
| `consolidation` | `loregraph consolidation worker`, which proposes changes to related accepted rules. |

The two worker containers start after `web` is healthy and keep running to
process new work. They use the same Neo4j database and embedding cache as `web`.
Only the worker containers receive the OpenAI API key.

## 1. Choose the account and supply sign-in settings

| Root directory | Cloud credentials on the agent machine | Location |
| --- | --- | --- |
| `deploy/terraform/aws` | Select an AWS profile or role with EC2 and VPC access and permission to read the public Ubuntu AMI parameter in Systems Manager. | `TF_VAR_region` defaults to `us-east-1`. |
| `deploy/terraform/gcp` | Use Application Default Credentials, enable the Compute Engine API and set `TF_VAR_project` to a billing-enabled project. The example uses instance SSH keys. | `TF_VAR_zone` defaults to `us-central1-a`. |
| `deploy/terraform/azure` | Sign in with the Azure CLI or a service principal and set `ARM_SUBSCRIPTION_ID`. The subscription needs the Compute and Network resource providers. | `TF_VAR_location` defaults to `eastus2`. |

Choose a DNS name you control. Register `https://YOUR-HOSTNAME/auth/callback` with your OpenID Connect provider. Have the client ID, client secret, issuer URL and first teammate's email ready.

Run the following commands from the checkout. Set `root` to the chosen directory. Replace the example SSH CIDR with the public address of the machine running Terraform, or its trusted network. The private key corresponding to the public key must be available to OpenSSH.

```sh
root=deploy/terraform/aws
export TF_VAR_ssh_cidr=203.0.113.8/32
export TF_VAR_ssh_public_key_file="$HOME/.ssh/id_ed25519.pub"
```

### AWS Secrets Manager

Create a JSON secret in AWS Secrets Manager before applying. Store these keys in it. Generate independent values for `LOREGRAPH_NEO4J_PASSWORD` and `LOREGRAPH_SESSION_KEY` with two runs of `openssl rand -hex 32`. For an existing deployment, use its current database password and session key.

- `LOREGRAPH_NEO4J_PASSWORD`
- `LOREGRAPH_SESSION_KEY`
- `LOREGRAPH_OIDC_CLIENT_SECRET`
- `LOREGRAPH_OPENAI_API_KEY` if you enable the OpenAI workers

With the AWS CLI v2 and Python 3.9 or later on the machine running Terraform, generate `host.env` for this mode.

```sh
sh deploy/terraform/configure.sh "$root" --secrets-manager
```

Set `LOREGRAPH_AWS_SECRET_ARN` to the secret's full ARN as a plain, unquoted value. Fill in `LOREGRAPH_PUBLIC_URL`, `LOREGRAPH_OIDC_ISSUER` and `LOREGRAPH_OIDC_CLIENT_ID`. To switch an existing `host.env` to this mode, add the ARN and remove the credential values you moved to the secret. The AWS CLI on the operator's machine reads the current secret version. Its profile or role needs `secretsmanager:GetSecretValue` on that ARN and `kms:Decrypt` if the secret uses a customer-managed key. The values go directly into Compose's environment and stay out of Terraform plans and state. Docker administrators on the VM can read the running containers' environment. [AWS CLI permissions for reading a secret](https://docs.aws.amazon.com/cli/latest/reference/secretsmanager/get-secret-value.html)

### Private environment file

For other providers, or AWS with file-based credentials, run `sh deploy/terraform/configure.sh "$root"`. The helper generates the database password and session signing key once. Fill in `LOREGRAPH_PUBLIC_URL` and the OIDC fields in `$root/host.env`. Keep the file private and save it for updates and backups.

### Add extraction and consolidation

With Secrets Manager, add `LOREGRAPH_OPENAI_API_KEY` to the JSON secret. Terraform starts both workers automatically when the key is present. With file-based credentials, set the key in `host.env` and append `:deploy/compose.openai.yaml` to `COMPOSE_FILE`. Both workers use the OpenAI API. [Worker settings and costs](deploy.md#3-enable-openai-workers)

To enable workers on an existing deployment by adding a key to the same ARN, use the [apply command for secret updates](#update-recover-or-remove-a-deployment).

## 2. Apply and connect DNS

For the shortest path, run `make deploy CLOUD=aws` (or `gcp`, `azure`, `host`). It checks the Compose settings, initializes Terraform and shows the plan for approval. On a first run it can also create the file-based settings for you.

Define this shell function from the checkout for the commands below. It loads the configured credentials for each Compose command.

```sh
compose() {
  sh deploy/terraform/host/with-settings.sh "$root/host.env" compose "$@"
}
```

To save a plan for review before applying, run these commands.

```sh
compose config --quiet
terraform -chdir="$root" init
terraform -chdir="$root" plan -out=deploy.tfplan
terraform -chdir="$root" apply deploy.tfplan
```

The apply installs Docker on a new Ubuntu host, builds the current checkout, starts Neo4j, LoreGraph and Caddy, and runs `loregraph doctor`. The installer accepts a new SSH host key on first contact. You can prepopulate known_hosts with a key verified through your provider. If a rebuilt VM presents a different key, verify it through the provider before replacing the saved key.

Point the hostname's DNS **A record** at the VM. For a new cloud VM, get its IP with `terraform -chdir="$root" output -raw public_ip`. An existing AAAA record must also reach this host or be removed. Caddy obtains the public TLS certificate after DNS resolves and ports 80 and 443 reach the VM. The VM, disk and public address incur charges while provisioned. [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https)

## 3. Invite the first user and verify the deployment

```sh
endpoint=$(terraform -chdir="$root" output -raw docker_host)
DOCKER_HOST="$endpoint" compose exec -T web loregraph auth invite you@example.com
curl --fail https://YOUR-HOSTNAME/auth
terraform -chdir="$root" plan -detailed-exitcode
```

The account page should offer sign-in. Sign in with the invited email, create a personal token and make a recall request with the MCP URL shown on the page. A second plan should exit with status 0. [Connect an agent](hosting.md#connect-an-agent-to-a-hosted-project)

If you enabled the workers, check that both are running.

```sh
DOCKER_HOST="$endpoint" compose ps extraction consolidation
```

Submit feedback with MCP `propose` and follow the job with `job_inspect`. To check consolidation, run `consolidation_scan` on a graph with two related accepted rules, then inspect the returned comparison ID. [Verify worker results](deploy.md#3-enable-openai-workers)

If startup fails, check SSH access with `ssh user@host docker info`, then run `DOCKER_HOST="$endpoint" compose logs --tail=60 web proxy neo4j`. Fix the cause and rerun the plan and apply. If Compose services were deleted manually, use `terraform -chdir="$root" apply -replace=module.host.terraform_data.deployment` to recreate them. Use Compose and the account page to check running services.

## Update, recover or remove a deployment

Keep the Terraform state and host settings available to the next operator. For team use, configure your usual access-controlled state backend. Run the same plan and apply after editing the app or settings. Normal updates reuse the named volumes. For a restart, use `DOCKER_HOST="$endpoint" compose restart`.

When changing values at the same Secrets Manager ARN, run `terraform -chdir="$root" apply -replace=module.host.terraform_data.deployment` to load the current version into Compose. Coordinate a database password change with Neo4j itself. Keep the session key available for recovery.

The cloud examples store Neo4j on the VM's boot disk. VM replacement and `terraform destroy` can delete the graph. Take an off-host backup before either operation. From the agent's checkout, export `DOCKER_HOST="$endpoint"` and follow the [backup guide](backup.md) with `$root/host.env` in place of `.env` and the `compose` function above in place of `docker compose`. With Secrets Manager, retain access to the credentials used by the backup. The copied `host.env` holds the ARN. Protect the Terraform state separately.

For recovery on a newly provisioned VM, run Compose `down` to remove its containers and keep its volumes. Restore `host.env` and make sure its credential source supplies the values used by the backup. Select a fresh data volume by appending a Compose overlay to `COMPOSE_FILE` in `host.env`. Give the volume a new name for each restore.

```yaml
volumes:
  neo4j_data:
    name: loregraph-recovered-data
```

Run the backup guide's guarded `tar` restore against that volume using the configured Compose project name (`loregraph` by default). Then run Terraform apply and verify the review with the original token. The previous data volume remains available.

For a disposable cloud deployment, `terraform -chdir="$root" destroy` removes the example's VM, address and network. Remove its DNS record separately. When using the standalone host module, destroy stops the Compose project and retains the host and named volumes.

## Use another cloud or an existing VM

Provide a dedicated Linux Docker host reachable over SSH, a stable address, and inbound TCP 80/443 plus restricted SSH. A new Ubuntu 24.04 host can use a login with passwordless sudo for Docker installation. On another distribution, install Docker first and grant the SSH login access to its daemon. That access provides administrator-level control of the host.

To deploy to an existing VM, use the same steps above with `root=deploy/terraform/host` and `export TF_VAR_docker_host=ssh://user@host`. Use your VM's address for DNS. The host module takes the place of the cloud root, so its repair address is `terraform_data.deployment`.

To add a cloud, copy a provider root and replace its VM and network definitions. Call the shared module with the SSH endpoint and a VM identifier that changes when the provider replaces the machine. Output its public IP and Docker endpoint for the commands above.

```hcl
module "host" {
  source      = "../host"
  docker_host = "ssh://${local.ssh_user}@${local.public_ip}"
  instance_id = local.vm_id
  manages_vm  = true
}
```

The agent uses the Compose files in this checkout on every provider. Adjust `COMPOSE_FILE` in `host.env` to add a service or overlay. For a custom overlay, run the repair command above when you change its contents.

## What has been tested

Each cloud root has a local Terraform test that checks its firewall rules using a mocked provider. Run `terraform -chdir="$root" init -backend=false`, then `terraform -chdir="$root" test` in a provider root. These tests use the real provider schemas without a cloud account. [Terraform mock providers](https://developer.hashicorp.com/terraform/language/tests/mocking)

The shared module has been exercised over SSH with a local Docker engine. An authenticated MCP client accepted a fictional merge over HTTPS and recalled it after a restart and restoration into a fresh volume. A separate local apply used a stub AWS CLI to verify Secrets Manager configuration, an invitation and HTTPS. The plan, Terraform state and apply output contained no fixture credentials, and a second plan reported no changes. Live AWS secret retrieval, VM provisioning, public DNS and sign-in with your identity provider still need a trial in a cloud account.
