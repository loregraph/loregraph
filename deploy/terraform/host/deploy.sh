#!/bin/sh
# Run by with-settings.sh on the operator's machine, from the checkout.
set -eu
compose() { sh "$(dirname "$0")/compose.sh" -p "$PROJECT" "$@"; }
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
