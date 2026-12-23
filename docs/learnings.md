# Save and recall guidance

A learning records a decision, the evidence for it, and where it applies. For a copyable first example, see [Getting started](getting-started.md).

## Shared guidance and personal preferences

The default audience is `shared`, including for existing learnings. Use it for
team conventions and repository risks. Use `personal` for a choice you want
agents to make when working with you. Everyone with access to the graph can
read it and its evidence. Only its creator can revise it, change its topics,
review changes or retire it. The audience and creator stay fixed across revisions.

Sign in on a shared service or [configure a local profile](database.md#attribute-memories-to-a-local-profile)
before saving a preference. Without an identity, default recall returns only shared guidance.

```sh
uv run loregraph remember "Keep examples inline in export tests." \
  --audience personal --file tests/test_exports.py \
  --source-id "manual:export-examples:1" \
  --evidence "I prefer inline examples in export tests."
uv run loregraph recall tests/test_exports.py --query "Add export test examples"
uv run loregraph recall tests/test_exports.py --audience shared
uv run loregraph recall tests/test_exports.py --audience personal
uv run loregraph actors
uv run loregraph list --audience personal --creator "<actor UUID>"
uv run loregraph recall tests/test_exports.py --audience personal --creator "<actor UUID>"
```

By default, `recall`, `list` and `annotations` include shared guidance and your
own preferences. All three accept `--audience personal --creator` to look up
one person's preferences for that request. The same file, module and task checks apply.
When you supply task text, each preference needs a task match. Sharing a file
or a topic with a matching rule is insufficient. File-only recall lists the applicable
guidance for those paths. Personal assessments stay out of the shared file
and module risk summaries.

## Save and maintain guidance

Commands return JSON. Start with a correction and a stable source ID identifying
that particular excerpt:

```sh
uv run loregraph remember "Use background jobs for parallel database work." \
  --source-id "manual:database-concurrency:1" \
  --evidence "Do not start raw threads that query the database. Use background jobs." \
  --rationale "Keep connection demand within configured worker concurrency."
```

Repeating this exact submission returns the same learning. Reusing the source ID
with different guidance, rationale, or evidence fails. Evidence text is preserved
exactly, including whitespace. Use a new source ID for a different excerpt.

Copy the top-level `id` from the result, then inspect or revise it:

```sh
loregraph_learning_id="<id from remember>"
uv run loregraph inspect "$loregraph_learning_id"
uv run loregraph list

uv run loregraph revise "$loregraph_learning_id" \
  "Use background jobs in production and separate processes in database concurrency tests." \
  --expected-revision 1 \
  --source-id "manual:database-concurrency:2" \
  --evidence "Tests need separate processes, each with its own connection pool." \
  --rationale "Bound production concurrency and isolate test connection pools."

uv run loregraph retire "$loregraph_learning_id" \
  --expected-revision 2 \
  --reason "This guidance has been replaced by a newer decision."
```

Each revision supplies the full guidance, rationale, scope, relationship targets,
and supporting evidence.
Omitting `--rationale` leaves the new revision without one. The learning ID stays
the same, and `inspect` shows every revision with its evidence. `--expected-revision`
must match the revision you inspected; a stale edit fails instead of overwriting
newer guidance. Repeating an identical revision request is safe.

`list` returns only the latest revision of active learnings, excluding revisions
that another learning has superseded. It includes scopes and relationship targets;
use `recall` to determine what applies to particular files. Retirement records
its reason and time, retains all history, and removes the learning from that
list. A retired learning cannot be revised or reactivated yet. Repeating the
original `remember` request returns its current state without reactivating it.

## Recall guidance for files

Define a module, record guidance for it, and recall the guidance while working on
another file in that module:

```sh
uv run loregraph module set core --glob 'src/loregraph/**/*.py'
uv run loregraph module list

uv run loregraph remember "Keep database operations asynchronous." \
  --source-id "manual:async-database:1" \
  --evidence "Keep Neo4j work in async functions." \
  --evidence-file src/loregraph/db.py \
  --module core

uv run loregraph recall src/loregraph/learnings/store.py src/loregraph/cli/common.py
```

`--evidence-file` records where the original correction came from. `--file` and
`--module` define where the guidance applies; repeat either option for multiple
targets. Their scopes are combined. With neither option, guidance applies across
the repository. File references alone do not restrict or broaden its scope.

Module globs match the whole repository-relative path, with case-sensitive
[`pathlib.full_match` semantics](https://docs.python.org/3.13/library/pathlib.html#pathlib.PurePath.full_match).
`*` matches within one path segment; `**` spans zero or more segments. Quote globs
to prevent shell expansion. Repeat `--glob` for multiple patterns. Running
`module set` again replaces that module's patterns and immediately changes which
files its guidance applies to. Historical revisions retain the module's name,
not a snapshot of its old patterns.

Recall is read-only and works for files that have never been recorded or do not
exist yet. Each learning appears once with a `matches` list showing the requested
file, scope kind, and any matching module and glob. `suppressed` explains matches
removed by exceptions or replacements. Evidence IDs can be followed through
`inspect`.

Relative paths start at the repository root, even when the command runs in a
subdirectory. Absolute paths are converted using `--repo-root /path/to/worktree`
or the current Git worktree root. Parent traversal and paths outside that root
are rejected. Worktrees using the same database share relative file identities.
The connection settings select the database; `--repo-root` only converts paths.

### Task-text search and context limits

```sh
uv run loregraph recall src/loregraph/learnings/store.py \
  --query "Prevent partial writes when saving a correction" --explain
uv run loregraph recall --query "Avoid exhausting SQL connections" --max-chars 3000
```

Task-text recall combines Neo4j full-text search, local semantic embeddings, and
graph matches when files are known. `--explain` adds channel ranks and scores.
Equal scores within a channel receive equal ranks. Graph ranking favors exact
file scopes, then modules with longer literal path prefixes, then repository scope.
The default limit is eight learnings and 6,000 characters for the complete,
compact JSON response. The budget counts the same text the agent receives.
Each learning either fits in full or counts toward `omitted`.

With file context, scope and explicit exceptions determine eligible candidates
before ranking. A path selects exact-file rules and the modules whose configured
patterns match it. Include the task text to narrow the response. For each file,
LoreGraph looks for a strong semantic match to the task, the literal query
phrase or a code identifier quoted in backticks. A semantic match to an
overridden rule can surface the file's exception. Once the task matches a file,
the ranking can also return complementary rules for it. A topic hint helps
order the results. For a broad inventory, supply just the paths.

On an unrelated edit, `learnings` can be empty and `omitted` zero. Matching
scope assessments, reviewed conflicts and explanations of explicit overrides
have their own fields and share the character budget. Check each rule's
`applicability` and `limitation` before using it. Without files,
`scope_checked` is false and the agent must establish scope itself.

### Exceptions and replacements

Both ends of an exception or replacement must be shared, or both must be
personal preferences of the same creator.

Use `--exception-to LEARNING_ID@REVISION` to record an exception. For example,
using the ID from the scoped `remember` command above:

```sh
loregraph_base="<id from the scoped remember command>"
uv run loregraph remember "The CLI entrypoint may use asyncio.run around the async core." \
  --source-id "manual:async-database:2" \
  --evidence "Keep the CLI boundary synchronous and database operations async." \
  --file src/loregraph/cli/common.py \
  --exception-to "$loregraph_base@1"

uv run loregraph recall src/loregraph/cli/common.py src/loregraph/learnings/store.py
```

The exception overrides the base rule for `cli/common.py`; the base still appears for
`learnings/store.py`. Retiring the exception restores the base rule. Nested exceptions
preserve the override chain so a more specific exception does not accidentally
restore an older rule.

Use `--supersedes LEARNING_ID@REVISION` for a deliberate replacement. The named
revision becomes obsolete everywhere, even outside the replacement's scope or
after the replacement is retired. Both histories remain inspectable. Revising
the old learning creates a new version that is considered separately. `inspect`
reports `superseded_by` for the current revision; its active/retired lifecycle
state remains separate from that replacement history.

Targets must be current, active revisions when a link is created. If two writers
submit different replacements for the same revision, one commits and the other
receives a conflict. Inspect the target before acting on that conflict. Links
remain bound to those versions. If a base learning changes, its old exception cannot
silently override the new revision; both may appear and need review.

`revise` accepts the same scope and relationship options as `remember`. Supply
the complete desired scope and links each time: omitted scope applies across the
repository, and omitted links are empty. An old supersession remains effective because
it records that a specific revision was replaced. Changing evidence file
references requires a new source ID, just like changing the original text.

## File and module annotations

Learning content accepts `annotations`, for example:

```json
{
  "scope": {"modules": ["jobs"]},
  "tags": ["high_volume"],
  "risk_level": "high",
  "derivation": "inferred",
  "reason": "The jobs table is large; naive queries are sensitive.",
  "applicability": "Changing queries against existing jobs.",
  "limitation": "Simply adding a job is not the sensitive operation."
}
```

This object goes inside the `annotations` list on a complete learning or proposal
submission. The module must already exist. An annotation must name files or
modules and have at least one tag or risk level. It belongs to that immutable
learning revision and inherits its evidence; its derivation defaults to `inferred`.
Inspect the source learning to audit the classification. Revision input replaces
the whole list, so preserve existing annotations when changing something else.

| Property | Meaning |
| --- | --- |
| `risk_level` | `low`, `medium`, or `high`, with a stated reason and condition |
| `high_volume` | Data size or traffic affects how the operation should be implemented |
| `shared_infrastructure` | Changes affect multiple consumers |
| `concurrency_sensitive` | Coordination, ordering, or capacity needs particular care |
| `security_boundary` | Code controls permissions or access between trust boundaries |
| `compatibility_boundary` | Consumers or independently deployed services need compatible contracts |
| `generated` | Output is regenerated from another source or tool |

File-based recall returns matching assessments in `annotations`, with their
source revision and matching paths. It checks parent scope and per-file
exceptions. It reserves up to half the context budget (at most 2,400 characters)
for unresolved conflicts and annotations. Ranked guidance uses the remaining
space first, followed by explanations of suppressed rules. Whole items must fit.
`omitted_annotations` and `omitted_conflicts` count warnings left out.
Use a narrower request or the unbounded file annotation lookup when needed:

```sh
uv run loregraph annotations app/models/job.rb
```

MCP exposes the same lookup as `annotations(files)`. A tag describes a conditional
assessment, not a ban on editing. Text-only recall does not establish which file
annotations apply.

File and Module nodes also expose rebuildable `tags`, `risk_level`, and
`annotation_revision_ids` properties. These summarize direct assignments from
active, current, unsuperseded revisions. Module membership is evaluated during
recall, so new matching files inherit guidance without creating a node. Use the
annotation nodes for reasons and conditions; raw summary properties do not
evaluate exceptions or applicability. Saving or retiring guidance refreshes the
summaries of the files and modules its revisions annotate; `loregraph index`
rebuilds every summary.

```cypher
MATCH (r:SearchableRevision)-[:HAS_ANNOTATION]->(a:ScopeAnnotation)-[:APPLIES_TO]->(scope)
RETURN r, a, scope
```
