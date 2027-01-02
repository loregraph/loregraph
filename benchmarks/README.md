# Retrieval benchmarks

| Benchmark | LoreGraph | ClickHouse Loom |
| --- | ---: | ---: |
| [LoCoMo](locomo.md): at least one cited turn in the first ten results | 70.7% | 61.4% |
| [Known-file recall](known-file-recall.md): all required rules in the first three results | 35/42 | 36/42 |
| [Known-file recall](known-file-recall.md): no guidance on unrelated edits | 27/36 | 23/36 |

These are the first local runs from December 13–14, 2026. Both systems used
`BAAI/bge-small-en-v1.5`. Each [saved run](results/) starts with a JSON
record of the settings, followed by one record per question or edit.
The source hashes describe the measured code. The public runners have been
adapted for these two tests, and the retrieval code in this checkout differs,
so new runs may yield different scores.

## Run locally

Use Docker, uv and a disposable [Loom 1.4.1 release stack](https://github.com/ClickHouse/loom/releases/tag/v1.4.1).
Set `loom_dir` to its absolute directory and configure the stack's `.env`:

```dotenv
LOOM_VERSION=1.4.1
LOOM_BIND_HOST=127.0.0.1
LOOM_PORT=0
COMPOSE_PROFILES=bundled
LOOM_IDENTITY_PROVIDER=single-user
LOOM_EMBEDDING_MODEL=local
LOOM_EMBEDDING_DIM=384
LOOM_LLM_PROVIDER=fake
LOOM_WEB_WORKERS=1
```

From the LoreGraph root in Bash, choose one test. For LoCoMo, the override
keeps similar turns searchable during bulk ingestion.

```bash
run_dir=$(mktemp -d)
stack=(docker compose -p "lg-bench-$$" -f "$loom_dir/compose.yaml")
# Include the next line only for LoCoMo:
stack+=(-f "$PWD/benchmarks/loom-conversation.compose.yaml")
"${stack[@]}" up -d --wait clickhouse loom
loom_url="http://$("${stack[@]}" port loom 7777)"
```

Run the commands in [LoCoMo](locomo.md#run) or [known-file recall](known-file-recall.md#run)
in the same shell. The runners manage a disposable Neo4j database.
Remove the disposable Loom stack and its volumes afterward:

```bash
"${stack[@]}" down -v
```
