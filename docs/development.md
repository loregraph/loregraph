# Develop and test LoreGraph

Install the locked dependencies with `uv sync --locked`.

## Run the checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest -q
```

Use `uv run ruff format .` to format code. Ruff checks common errors, imports,
modern Python usage, and likely bugs. ty checks types using the project's Python
version and virtual environment. Both are configured in `pyproject.toml`.

Pytest requires Docker. It starts one disposable Neo4j container on a dynamically
assigned local port, initializes its schema, and removes the container and its
volumes afterward. It never uses the database configured in `.env`. The tests
cover duplicate submissions, revision and retirement history, rollback,
file/module scopes, exceptions, replacements, read-only recall, and path identity
across real Git worktrees, hybrid ranking, bounded output, and search index updates.
They also cover proposal review, original evidence preservation, hook repository
boundaries, and recovery after a separate worker process exits. Pytest uses
controlled embeddings and extraction; real-model and fresh-agent checks run separately.
They also cover legacy evidence, multiple citations, reinforcing existing rules,
stale synthesis targets, counterevidence, and authored conversation context.
Scope annotation checks cover matching, exceptions, budget omissions, and cleanup
after revision/retirement. Consolidation checks cover reviewed merge/replacement,
dismissal, evidence stances, stale inputs, conflict recall, and failure retries.
`tests/fixtures/learning-transfer.json` supplies a small synthetic manual evaluation
with original, nearby, different-implementation, and counterexample tasks. Keep
its expected decisions out of model inputs.

The small example in [tests/fixtures/learning.json](../tests/fixtures/learning.json)
can grow as the data model settles. Use the real CLI for additional smoke checks;
keep one-off validation scripts outside the repository.
