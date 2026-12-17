#!/bin/sh
# Scope Compose settings and optional deployment secrets to one command.
set -eu
config_file=${1:?Pass the path to host.env}
shift

if [ "${1:-}" = compose ]; then
    shift
    set -- sh "$(dirname "$0")/compose.sh" "$@"
fi

unset DOCKER_CONTEXT COMPOSE_FILE COMPOSE_PROJECT_NAME COMPOSE_PROFILES
# Exported values take precedence over host.env in Compose.
for key in $(env | sed -n 's/^\(LOREGRAPH_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$key"; done
export LOREGRAPH_CONFIG="$config_file"

# Read the literal ARN from the settings file without evaluating the file as shell code.
secret_setting=$(sed -n '/^LOREGRAPH_AWS_SECRET_ARN=/p' "$config_file")
if [ -n "$secret_setting" ]; then
    exec python3 "$(dirname "$0")/with-secret.py" "${secret_setting#*=}" "$@"
fi
exec "$@"
