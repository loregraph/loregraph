#!/bin/sh
# Run from the checkout to create the private Compose settings.
set -eu
config=${1:-.env}
mode=${2:-}
case "$mode" in
    ''|--secrets-manager) ;;
    *) echo "Usage: configure.sh [ENV_FILE [--secrets-manager]]" >&2; exit 1 ;;
esac
if [ -e "$config" ] || [ -L "$config" ]; then
    echo "$config already exists. Keep its credentials and edit it directly." >&2
    exit 1
fi

umask 077
tmp=$(mktemp "$(dirname "$config")/.host.env.XXXXXX")
trap 'rm -f "$tmp"' EXIT
cat > "$tmp" <<ENV
COMPOSE_PROJECT_NAME=loregraph
COMPOSE_FILE=compose.yaml:deploy/compose.team.yaml:deploy/compose.https.yaml
LOREGRAPH_PUBLIC_URL=
LOREGRAPH_OIDC_ISSUER=https://accounts.google.com
LOREGRAPH_OIDC_CLIENT_ID=
ENV
if [ "$mode" = --secrets-manager ]; then
    echo 'LOREGRAPH_AWS_SECRET_ARN=' >> "$tmp"
else
    database_password=$(openssl rand -hex 32)
    session_key=$(openssl rand -hex 32)
    cat >> "$tmp" <<ENV
LOREGRAPH_OIDC_CLIENT_SECRET=
LOREGRAPH_NEO4J_PASSWORD=$database_password
LOREGRAPH_SESSION_KEY=$session_key
ENV
fi
# Linking fails if another setup has already created the settings.
ln "$tmp" "$config"
echo "Edit $config with your HTTPS origin and sign-in settings."
