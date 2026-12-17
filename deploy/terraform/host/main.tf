terraform {
  required_version = ">= 1.7, < 2.0"
}

variable "docker_host" {
  description = "Docker endpoint, such as ssh://ubuntu@203.0.113.10 or a local unix:// socket."
  type        = string
  validation {
    condition     = can(regex("^ssh://[A-Za-z_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*$|^unix:///.+$", var.docker_host))
    error_message = "Use ssh://user@host (SSH aliases are supported) or an absolute unix:// socket."
  }
}

variable "instance_id" {
  description = "Identity of the VM so replacing it also redeploys LoreGraph."
  type        = string
  default     = ""
}

variable "manages_vm" {
  description = "True when the calling Terraform root also destroys the VM and its disk."
  type        = bool
  default     = false
}

variable "compose_project" {
  description = "Stable Docker Compose project name on this host."
  type        = string
  default     = "loregraph"
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9_-]*$", var.compose_project))
    error_message = "Use lowercase letters, digits, hyphens or underscores."
  }
}

locals {
  repo   = abspath("${path.module}/../../..")
  config = abspath("${path.root}/host.env")
  # Track the files Docker uses to build the app, plus the Compose definitions.
  inputs = setunion(
    ["Dockerfile", ".dockerignore", "pyproject.toml", "uv.lock", "README.md", "LICENSE", "hatch_build.py", "compose.yaml"],
    fileset(local.repo, "src/loregraph/**/*.py"),
    fileset(local.repo, "skills/**/*.md"), fileset(local.repo, "skills/**/*.py"),
    fileset(local.repo, "web/explorer/src/**"), fileset(local.repo, "web/explorer/*.json"),
    ["web/explorer/index.html"], fileset(local.repo, "deploy/compose.*.yaml")
  )
}

# On an existing host stop this stack at teardown and retain named volumes.
# Keep teardown separate so editing the app or its settings uses Compose's update.
resource "terraform_data" "existing_host" {
  count            = var.manages_vm ? 0 : 1
  triggers_replace = { endpoint = var.docker_host, project = var.compose_project }
  provisioner "local-exec" {
    when    = destroy
    command = "unset DOCKER_CONTEXT COMPOSE_FILE; docker compose -p \"$PROJECT\" down --remove-orphans"
    # Discover containers by their project label, outside any checkout or .env.
    working_dir = "/"
    environment = {
      DOCKER_HOST = self.triggers_replace.endpoint
      PROJECT     = self.triggers_replace.project
    }
  }
}

resource "terraform_data" "deployment" {
  depends_on = [terraform_data.existing_host]
  triggers_replace = {
    endpoint = var.docker_host
    project  = var.compose_project
    instance = var.instance_id
    config   = try(filesha256(local.config), null)
    installer = sha256(jsonencode([
      for file in ["deploy.sh", "with-settings.sh", "with-secret.py", "compose.sh", "workers.env"] : filesha256("${path.module}/${file}")
    ]))
    source = sha256(jsonencode({ for file in local.inputs : file => filesha256("${local.repo}/${file}") }))
  }
  lifecycle {
    precondition {
      condition     = fileexists(local.config)
      error_message = "Create host.env beside the root module with deploy/terraform/configure.sh and fill in the HTTPS and OIDC settings."
    }
  }

  provisioner "local-exec" {
    command     = "sh deploy/terraform/host/with-settings.sh \"$LOREGRAPH_CONFIG\" sh deploy/terraform/host/deploy.sh"
    working_dir = local.repo
    environment = {
      DOCKER_HOST      = var.docker_host
      PROJECT          = var.compose_project
      LOREGRAPH_CONFIG = local.config
    }
  }
}

output "docker_host" {
  value = var.docker_host
}
