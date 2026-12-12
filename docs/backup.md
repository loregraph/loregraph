# Back up and restore a hosted graph

Use this procedure for the [single-host Docker Compose deployment](deploy.md).
It saves the whole Neo4j data volume, including review evidence, revision history,
invitations and token records. Save the host's private `.env` alongside it so
the restored service uses the same database password and sign-in settings.
The embedding cache can be downloaded again.

## Take a backup

Run this in the deployed checkout during a maintenance window. Set `backup_root`
to a private directory your account can write to. The service is offline while
the volume is archived. If you run workers outside this Compose project, pause
them for the same window.

```sh
(
  set -eu
  umask 077
  backup_root=/srv/backups/loregraph
  install -d -m 700 "$backup_root"
  backup=$(mktemp -d "$backup_root/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
  install -m 600 .env "$backup/host.env"
  git rev-parse HEAD > "$backup/revision"

  docker compose stop
  trap 'docker compose up -d --wait' EXIT
  docker compose run --rm --no-deps -T --user 0:0 --entrypoint tar \
    neo4j -C /data -czf - . > "$backup/neo4j-data.tar.gz.partial"
  gzip -t "$backup/neo4j-data.tar.gz.partial"
  mv "$backup/neo4j-data.tar.gz.partial" "$backup/neo4j-data.tar.gz"
  (cd "$backup" && sha256sum neo4j-data.tar.gz host.env revision > SHA256SUMS)
  trap - EXIT
  docker compose up -d --wait
  echo "Backup saved in $backup"
)
```

Check `docker compose ps` after the services restart. Copy the completed directory
to encrypted storage outside the host. It contains the graph and deployment
secrets, including any worker API key in `.env`. Keep a separate copy of your
reverse proxy configuration and any settings you supply outside `.env`.

## Restore on a fresh host

Copy the backup directory to the recovery host. Start in a fresh clone of the
deployment repository with Docker available. Set `backup` to the copied directory.
The project name below creates separate volumes. If rehearsing on the original
host, stop the source stack first or assign the restored stack unused loopback
ports and a matching public URL.

```sh
export COMPOSE_PROJECT_NAME=loregraph-recovered
(
  set -eu
  backup=/srv/backups/loregraph/REPLACE-WITH-BACKUP-DIRECTORY
  (cd "$backup" && sha256sum -c SHA256SUMS)
  git switch --detach "$(cat "$backup/revision")"
  install -m 600 "$backup/host.env" .env

  docker compose run --rm --no-deps -T --user 0:0 --entrypoint sh neo4j -ec '
    existing=$(find /data -mindepth 1 ! -type d -print -quit)
    if [ -n "$existing" ]; then
      echo "Restore requires an empty data volume." >&2
      exit 1
    fi
    exec tar -xzpf - -C /data
  ' < "$backup/neo4j-data.tar.gz"
  docker compose up -d --build --wait
  docker compose exec -T web loregraph doctor
)
```

Keep using the recovery project name for subsequent Compose commands. Restore
the public URL and its HTTPS proxy before reconnecting teammates. With an
unexpired personal token from before the backup, recall a known rule, inspect
its original quotes and open an accepted review to check the reviewer and
decision. The doctor command checks database connectivity. These last checks
verify that you recovered the intended graph.
