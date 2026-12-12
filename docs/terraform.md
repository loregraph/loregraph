# Deploy LoreGraph with Terraform

Give your agent this instruction, along with the cloud account and region it may use.

> Follow docs/terraform.md to deploy this checkout for one repository. Use my chosen cloud and hostname. Show me the infrastructure plan, deploy it, invite my email and verify the HTTPS account page. Use the private host.env file for credentials.

Pick [AWS](../deploy/terraform/aws), [Google Cloud](../deploy/terraform/gcp) or [Azure](../deploy/terraform/azure). Each example provisions a dedicated Ubuntu VM with 2 vCPUs, 8 GB of memory, a 40 GB boot disk, a static public IPv4 address and firewall rules. Only ports 80 and 443 are open to everyone. SSH is restricted to the CIDR you supply. For another provider or an existing VM, [use the same host module](#use-another-cloud-or-an-existing-vm).

The agent needs a checkout, Terraform 1.7 or later in the 1.x series, OpenSSH, OpenSSL, and the Docker CLI with Compose v2 and Buildx on Linux or macOS. It builds the app on the VM using Docker over SSH. The VM needs outbound internet for packages, images and the embedding model. [How Docker connects over SSH](https://docs.docker.com/engine/security/protect-access/)

## 1. Choose the account and supply sign-in settings

| Root directory | Cloud credentials on the agent machine | Location |
| --- | --- | --- |
| `deploy/terraform/aws` | Select an AWS profile or role with EC2, VPC and public SSM parameter read access. | `TF_VAR_region` defaults to `us-east-1`. |
| `deploy/terraform/gcp` | Use Application Default Credentials, enable the Compute Engine API and set `TF_VAR_project` to a billing-enabled project. The example uses instance SSH keys. | `TF_VAR_zone` defaults to `us-central1-a`. |
| `deploy/terraform/azure` | Sign in with the Azure CLI or a service principal and set `ARM_SUBSCRIPTION_ID`. The subscription needs the Compute and Network resource providers. | `TF_VAR_location` defaults to `eastus2`. |

Choose a DNS name you control. Register `https://YOUR-HOSTNAME/auth/callback` with your OpenID Connect provider. Have the client ID, client secret, issuer URL and first teammate's email ready.

Run the following commands from the checkout. Set `root` to the chosen directory. Replace the example SSH CIDR with the public address of the machine running Terraform, or its trusted network. The private key corresponding to the public key must be available to OpenSSH.

```sh
root=deploy/terraform/aws
export TF_VAR_ssh_cidr=203.0.113.8/32
export TF_VAR_ssh_public_key_file="$HOME/.ssh/id_ed25519.pub"
sh deploy/terraform/configure.sh "$root"
```

Open `$root/host.env` in a private editor. Fill in `LOREGRAPH_PUBLIC_URL` with your HTTPS origin and the OIDC fields with your provider's values. The helper generates the database password and session signing key once. Keep this file for updates and backups. To enable workers, append `:deploy/compose.openai.yaml` to `COMPOSE_FILE` and add the OpenAI key to this file. [Worker settings and costs](deploy.md#3-enable-openai-workers)

## 2. Apply and connect DNS

For the shortest path, run `make deploy CLOUD=aws` (or `gcp`, `azure`, `host`). It checks the Compose settings, initializes Terraform and shows the plan for approval. On a first run it can also create the private settings file for you.

For an agent that needs to save the plan for review, use these equivalent commands from the checkout.

```sh
docker compose --env-file "$root/host.env" config --quiet
terraform -chdir="$root" init
terraform -chdir="$root" plan -out=deploy.tfplan
terraform -chdir="$root" apply deploy.tfplan
```

The apply installs Docker on a new Ubuntu host, builds the current checkout, starts Neo4j, LoreGraph and Caddy, and runs `loregraph doctor`. The installer accepts a new SSH host key on first contact. You can prepopulate known_hosts with a key verified through your provider. If a rebuilt VM presents a different key, verify it through the provider before replacing the saved key.

Point the hostname's DNS **A record** at the VM. For a new cloud VM, get its IP with `terraform -chdir="$root" output -raw public_ip`. An existing AAAA record must also reach this host or be removed. Caddy obtains the public TLS certificate after DNS resolves and ports 80 and 443 reach the VM. The VM, disk and public address incur charges while provisioned. [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https)

## 3. Invite the first user and verify the deployment

```sh
endpoint=$(terraform -chdir="$root" output -raw docker_host)
docker --host "$endpoint" compose --env-file "$root/host.env" exec -T web loregraph auth invite you@example.com
curl --fail https://YOUR-HOSTNAME/auth
terraform -chdir="$root" plan -detailed-exitcode
```

The account page should offer sign-in. Sign in with the invited email, create a personal token and make a recall request with the MCP URL shown on the page. A second plan should exit with status 0. [Connect an agent](hosting.md#connect-an-agent-to-a-hosted-project)

If startup fails, check SSH access with `ssh user@host docker info`, then run `docker --host "$endpoint" compose --env-file "$root/host.env" logs --tail=60 web proxy neo4j`. Fix the cause and rerun the plan and apply. If Compose services were deleted manually, use `terraform -chdir="$root" apply -replace=module.host.terraform_data.deployment` to recreate them. Terraform tracks the deployment inputs. Use Compose and the account page to check running services.

## Update, recover or remove a deployment

Keep the Terraform state and private environment file available to the next operator. For team use, configure your usual access-controlled state backend. Run the same plan and apply after editing the app or settings. Normal updates reuse the named volumes. For a restart, use `docker --host "$endpoint" compose --env-file "$root/host.env" restart`.

The cloud examples store Neo4j on the VM's boot disk. VM replacement and `terraform destroy` can delete the graph. Take an off-host backup before either operation. From the agent's checkout, export `DOCKER_HOST="$endpoint"`, unset `DOCKER_CONTEXT`, and follow the [backup guide](backup.md) with `$root/host.env` as the private configuration file. Pass `--env-file "$root/host.env"` to Compose. Protect the Terraform state separately.

For recovery on a newly provisioned VM, run Compose `down` to remove its containers and keep its volumes. Restore the backed-up credentials into `$root/host.env` and select a fresh data volume. Append a Compose overlay to `COMPOSE_FILE` in that file with the following contents. Give the volume a new name for each restore.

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

The shared module has been exercised over SSH with a local Docker engine. An authenticated MCP client accepted a fictional merge over HTTPS and recalled it after a restart and restoration into a fresh volume. A second plan reported no changes. Live VM provisioning, public DNS and sign-in with your identity provider still need a trial in a cloud account.
