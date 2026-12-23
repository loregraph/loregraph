# Database setup and maintenance

Each repository has its own Neo4j database. Run these commands from the LoreGraph checkout. For a first installation, follow [Getting started](getting-started.md).

## Local setup

Install [uv](https://docs.astral.sh/uv/) and Docker with Compose, then run these
commands from the LoreGraph checkout:

```sh
cp .env.example .env
uv sync --locked
docker compose up -d --wait
uv run loregraph schema init
uv run loregraph index
uv run loregraph doctor
```

The project uses Python 3.13. `uv sync` installs the locked dependencies,
including Ruff and ty. `.env` is ignored by Git; its example password is for
local development. Docker exposes Neo4j only on the loopback interface.

The first `remember`, `revise`, task-text `recall`, or nonempty `index` call
downloads the local embedding model to `.local/models`. After that, embeddings
can run offline. `LOREGRAPH_EMBEDDING_CACHE` can select a shared cache directory.
After upgrading from phase 3, run `schema init` and `index` to make existing
guidance searchable. After upgrading to phase 8, run `schema init` again to add
the evidence search index, then `index` to include applicability and limits in
existing search entries. Single-source records remain readable without rewriting
their evidence or revision history.

After upgrading to phase 9, rerun `schema init` for annotation and consolidation
constraints. Restart existing MCP server sessions to load the new tools. Old
learnings have no annotations until reviewed and revised; no reindex is required.

After upgrading to phase 12, rerun `schema init` on hosted graphs to add the
constraints for OAuth clients and connection requests. The Docker deployment
runs it at startup.

Open the Neo4j browser at <http://localhost:7474>. The username is `neo4j` and
the password is `LOREGRAPH_NEO4J_PASSWORD` from `.env`. Docker applies that
password when it creates the database; editing `.env` does not change the
password of an existing database.

To see current guidance and its evidence without operational records or old
revisions, run this in Neo4j Browser:

```cypher
MATCH (l:Learning {status: 'active'})-[history:HAS_REVISION]->(r:LearningRevision)
WHERE r.number = l.current_revision
  AND NOT EXISTS { (:LearningRevision)-[:SUPERSEDES]->(r) }
OPTIONAL MATCH (e:Evidence)-[citation:SUPPORTS|CHALLENGES]->(r)
OPTIONAL MATCH (r)-[scope:APPLIES_TO]->(target)
RETURN l, history, r, e, citation, scope, target
LIMIT 200
```

An unrestricted graph query includes historical snapshots. Similar revisions of
one learning can appear together there, while recall returns only its current
eligible revision. `loregraph inspect <learning-id>` shows that history on purpose.
Use the node's `id` property with LoreGraph tools; Neo4j's displayed element ID is
an internal database identifier.

Evidence does not have to produce a learning. It may still be queued, have a
pending or dismissed proposal, or contain no durable guidance. Completed jobs
record `result_reason`; older jobs may not have one. A source can also support a
historical revision or a learning saved directly without a proposal. To find
sources with no learning citation anywhere, including history:

```cypher
MATCH (e:Evidence)
WHERE NOT EXISTS { (e)-[:SUPPORTS|CHALLENGES]->(:LearningRevision) }
OPTIONAL MATCH (j:ExtractionJob)-[:EXTRACTS]->(e)
OPTIONAL MATCH (j)-[:PROPOSED]->(p:Proposal)
RETURN e.source_id, e.text, j.id AS job_id, j.status AS job_status,
       j.result_reason, p.id AS proposal_id, p.status AS proposal_status
```

`schema init` creates unique ID constraints for `Evidence`, `Learning`,
`LearningRevision`, `File`, and `Module`, waits for their backing indexes, and
checks their definitions. It is safe to rerun when upgrading from an earlier phase.
The current schema also includes `Proposal` and `ExtractionJob` IDs.
It does not alter or drop existing constraints. `doctor` only reads the database
and exits with a nonzero status if connectivity or the required schema fails.
Container readiness uses a lightweight HTTP probe. Authenticated Bolt access
and schema validation remain the responsibility of `doctor` and startup checks;
health polling does not launch a separate Java process for every check.

Each process opens one Neo4j connection pool per database it uses. The hosted
service checks every configured project's connectivity and schema at startup.
The stdio MCP server checks on its first database operation. Later operations
reuse the pool.

Database files live in the Compose project's `neo4j_data` volume and survive
container restarts and recreation. Use `docker compose stop` to stop Neo4j.
`docker compose down` also preserves the volume; adding `--volumes` deletes it.

## Configuration

Commands read `.env` in the current working directory, or the file named by
`LOREGRAPH_ENV_FILE`. Environment variables override values from that file.
Use a separate configuration and database for each repository.

| Variable | Default | Purpose |
| --- | --- | --- |
| `LOREGRAPH_NEO4J_URI` | `bolt://127.0.0.1:7687` | Database connection address |
| `LOREGRAPH_NEO4J_USERNAME` | `neo4j` | Database user |
| `LOREGRAPH_NEO4J_PASSWORD` | Required | Database password |
| `LOREGRAPH_NEO4J_DATABASE` | `neo4j` | Database used by every session |
| `LOREGRAPH_EMBEDDING_CACHE` | `.local/models` | Downloaded local embedding model |
| `LOREGRAPH_CONSOLIDATION_SCHEDULE` | Unset | Optional five-field UTC cron expression for the consolidation worker |

The Compose setup starts one Neo4j Community instance for one repository.
[Community supports one user database per instance](https://neo4j.com/docs/operations-manual/current/database-administration/).
A separate repository needs a separate instance and data volume. To run another
instance with this Compose file, use a separate Compose project name and env
file, setting `LOREGRAPH_BOLT_PORT` and `LOREGRAPH_HTTP_PORT` to unused local
ports. Set that environment file's `LOREGRAPH_NEO4J_URI` to the chosen Bolt port.
One LoreGraph web service can connect to all of these databases.

### Configure another local repository

Run `uv run loregraph project create catalog` to start a separate database
and initialize its schema. The generated `.local/catalog.env` stores the
Compose project name, ports and credentials. From the LoreGraph checkout,
use `docker compose --env-file .local/catalog.env stop` to stop that database
and `docker compose --env-file .local/catalog.env up -d --wait` to restart it.
[Serve multiple projects](hosting.md#host-several-projects-on-one-service)

To choose the ports and password manually, run these commands from the
LoreGraph checkout instead:

```sh
mkdir -p .local
cp .env.example .local/catalog.env
```

In `.local/catalog.env`, choose a database password and set the following
values. This example assumes ports 7688 and 7475 are available.

```dotenv
LOREGRAPH_NEO4J_URI=bolt://127.0.0.1:7688
LOREGRAPH_BOLT_PORT=7688
LOREGRAPH_HTTP_PORT=7475
```

```sh
docker compose -p loregraph-catalog --env-file .local/catalog.env up -d --wait
LOREGRAPH_ENV_FILE=.local/catalog.env uv run loregraph schema init
LOREGRAPH_ENV_FILE=.local/catalog.env uv run loregraph doctor
```

Use the absolute path to `.local/catalog.env` in the catalog repository's
[agent configuration](agents.md). Its worktrees can share that connection.
Use the same Compose project name and env file to stop or restart its database.

## Attribute memories to a local profile

Run `uv run loregraph schema init` once when upgrading an existing graph to
create the actor ID constraint and creator index. Earlier records keep unknown
attribution.

To label your CLI, MCP, hook, and browser writes, generate a UUID with
`uuidgen` and set both values in your local
LoreGraph environment file.

```dotenv
LOREGRAPH_LOCAL_ACTOR_ID=8f45f1ad-086b-4c21-94f6-7940c13db456
LOREGRAPH_LOCAL_ACTOR_NAME="Ana"
```

Use your generated UUID in place of the example. Use the same UUID in each
worktree when you want its writes associated with the same profile. Restart
long-running LoreGraph clients after changing the environment. Local names
are self-reported. Leave both settings unset to write with unknown attribution.
An unidentified session can save shared guidance only. A local profile lets you
save and recall [personal preferences](learnings.md#shared-guidance-and-personal-preferences).
Anyone with access to the local configuration can choose a profile ID. Use
hosted sign-in for verified ownership on a team graph.

`loregraph inspect` shows the learning creator, each revision's author, and
the submitter of cited evidence. Proposal and consolidation details also
identify their generator, last editor, and reviewer. Run

```sh
uv run loregraph actors
```

to look up saved actor IDs and their display names and types. For a shared
graph, [set up sign-in and invite reviewers](hosting.md#share-a-repository-graph-with-invited-teammates).
