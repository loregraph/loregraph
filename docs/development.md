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

Pytest requires Docker with Compose. It starts disposable Neo4j containers on
local ports, initializes their schemas and removes the containers and volumes
afterward. It never uses the database configured in `.env`. The tests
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

To test read-only Cypher queries on the shared explorer's graph, run
`npm --prefix web/explorer ci` and `npm --prefix web/explorer test` with
Node.js 22.12 or later. These tests use the same WebAssembly engine as the browser.

The small example in [tests/fixtures/learning.json](../tests/fixtures/learning.json)
can grow as the data model settles. Use the real CLI for additional smoke checks;
keep one-off validation scripts outside the repository.

When adding an MCP tool, call it through the FastMCP client in a behavior test
and update `test_mcp_tool_hints` in `tests/test_server.py`. Check all four
boolean hints as clients receive them. Version checks prevent duplicate edits
on retry. A repeated `consolidation_scan` can advance to another batch.

## Build a wheel

From a checkout with uv and Node.js 22.12 or later, run `uv build`. It writes a source archive and a wheel to `dist/`. The wheel build installs the locked frontend dependencies and compiles the explorer in a temporary directory. Docker uses the explorer from its Node build stage. Editable Python installs can use `make explorer` to build and serve the checkout’s frontend.

The explorer build writes `assets/third-party-licenses.md` into the files
shipped by both the Python wheel and the Docker image. When an npm package
omits its license text, keep the upstream notice in `web/explorer/licenses/`
under the package name and version. The build uses that copy for the notice.

To check a wheel as a user would, install it in a new environment outside the checkout, start the explorer against an initialized graph, and run `loregraph skills-path` to find both skills. [Wheel installation](explorer.md#install-from-a-wheel)

## Publish a release

1. Open a pull request against `main` in the public repository. Update the
   version in `pyproject.toml` and `uv.lock`. Review the full diff from the
   previous release tag and check that it includes the changes you intend to
   ship. Keep private plans and trial data out of the public checkout.
2. Merge after the required CI checks pass. Verify that the merge commit on
   `main` has the same tree as the reviewed pull request. Review any difference
   before proceeding.
3. From a clean checkout of that commit, build the wheel and source archive
   with `uv build`. Create a checkout archive from the same commit with
   `git archive` and generate SHA-256 checksums for all three archives.
4. Push an annotated `vX.Y.Z` tag pointing at the verified merge commit. Publish
   the GitHub release with upgrade notes, all three archives, and `SHA256SUMS`.
   Download the published files and verify their checksums.

## Set up a new GitHub repository

GitHub keeps the About description and topics in repository settings. When
publishing LoreGraph in a fresh repository, run this from its checkout.

```sh
gh repo edit --description 'Repository memory for coding agents. Save code review feedback, recall it by task or file, and review proposed rule changes with their evidence. Self-hosted on Neo4j.' \
  --add-topic agent-memory,ai-agents,claude-code,code-review,codex,knowledge-graph,long-term-memory,mcp-server,neo4j,self-hosted
```
