#!/bin/sh
# Create the private Compose settings beside the selected Terraform root.
set -eu
root=${1:?Usage: configure.sh TERRAFORM_DIRECTORY}
umask 077
tmp=$(mktemp "$root/.host.env.XXXXXX")
trap 'rm -f "$tmp"' EXIT
database_password=$(openssl rand -hex 32)
session_key=$(openssl rand -hex 32)
cat > "$tmp" <<ENV
COMPOSE_PROJECT_NAME=loregraph
COMPOSE_FILE=compose.yaml:deploy/compose.team.yaml:deploy/compose.https.yaml
LOREGRAPH_PUBLIC_URL=
LOREGRAPH_OIDC_ISSUER=https://accounts.google.com
LOREGRAPH_OIDC_CLIENT_ID=
LOREGRAPH_OIDC_CLIENT_SECRET=
LOREGRAPH_NEO4J_PASSWORD=$database_password
LOREGRAPH_SESSION_KEY=$session_key
ENV
# Linking fails if the operator already has settings, including on concurrent runs.
ln "$tmp" "$root/host.env"
echo "Edit $root/host.env with your HTTPS origin and OIDC credentials."
