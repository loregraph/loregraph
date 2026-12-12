#!/bin/sh
# Executed by Terraform on the operator's machine, from the LoreGraph checkout.
set -eu
config_file=${LOREGRAPH_CONFIG:?Set the deployment environment file}
unset DOCKER_CONTEXT COMPOSE_FILE COMPOSE_PROJECT_NAME COMPOSE_PROFILES
# Compose gives exported variables precedence over the selected environment file.
# Use this deployment's credentials even if the agent works on other graphs.
for key in $(env | sed -n 's/^\(LOREGRAPH_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$key"; done
compose() { docker compose -p "$PROJECT" --env-file "$config_file" "$@"; }
compose config --quiet
services=$(compose config --services)
for name in neo4j web proxy; do
  echo "$services" | grep -Fxq "$name" || { echo "host.env must enable the $name service." >&2; exit 1; }
done

case "$DOCKER_HOST" in
  ssh://*)
    target=${DOCKER_HOST#ssh://}
    # Allow time for the VM to boot. OpenSSH rejects changed host keys.
    attempt=0
    until ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new "$target" true; do
      attempt=$((attempt + 1))
      [ "$attempt" -lt 36 ] || { echo "Could not connect to $target over SSH." >&2; exit 1; }
      sleep 5
    done
    ssh -T -o BatchMode=yes "$target" 'sh -se' <<'REMOTE'
if docker info >/dev/null 2>&1; then exit 0; fi
if command -v cloud-init >/dev/null; then
  cloud-init status --wait >/dev/null || [ "$?" -eq 2 ]
fi
if ! command -v docker >/dev/null; then
  sudo -n apt-get -o DPkg::Lock::Timeout=180 update -qq
  sudo -n env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=180 install -y docker.io
fi
sudo -n systemctl enable --now docker
sudo -n usermod -aG docker "$(id -un)"
REMOTE
    ;;
esac

docker info >/dev/null
compose up -d --build --remove-orphans --wait
compose exec -T web loregraph doctor
