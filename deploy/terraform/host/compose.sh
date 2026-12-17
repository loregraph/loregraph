#!/bin/sh
set -eu
config_file=${LOREGRAPH_CONFIG:?Run through with-settings.sh}

# Only Secrets Manager supplies the key in the process environment.
if [ -n "${LOREGRAPH_OPENAI_API_KEY:-}" ]; then
    services=$(docker compose --env-file "$config_file" config --services)
    # Preserve existing Compose overrides for deployments that already enable both workers.
    if ! printf '%s\n' "$services" | grep -Fxq extraction ||
       ! printf '%s\n' "$services" | grep -Fxq consolidation; then
        set -- --env-file "$(dirname "$0")/workers.env" "$@"
    fi
fi

exec docker compose --env-file "$config_file" "$@"
