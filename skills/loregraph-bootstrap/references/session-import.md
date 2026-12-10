# Local session reader and import commands

Use `scripts/session_messages.py` from the skill directory. It uses Git to find
the target worktrees and reads native JSONL files locally. `list` shows session
metadata only. `read` emits one authored message per JSON line for the selected
transcript and date range. The reader skips tool calls, tool results, injected
instruction blocks it recognizes, and Claude Code subagent messages. Review the
meaning and authorship before using any text as evidence.

```sh
python3 "$SKILL_DIR/scripts/session_messages.py" list --repository /path/to/checkout
python3 "$SKILL_DIR/scripts/session_messages.py" list --repository /path/to/checkout \
  --harness claude --since 2026-10-01 --until 2026-10-15
python3 "$SKILL_DIR/scripts/session_messages.py" read --repository /path/to/checkout \
  --since 2026-10-01 --until 2026-10-15 --transcript /path/from/list.jsonl
```

Use `--offset` and `--limit` to page through metadata or selected messages.
Choose smaller date ranges if recent sessions dominate the list. List dates
come from transcript metadata and file modification time. Read dates come from
message timestamps. Explicit `read --transcript` also supports a local exported
JSONL file in either native format. Use `--former-worktree` only for an explicit
path known to belong to the target repository.

Codex discovery searches `sessions` and `archived_sessions` under `CODEX_HOME`
or `~/.codex`. Claude Code discovery searches `projects` under
`CLAUDE_CONFIG_DIR` or `~/.claude`. A transcript available only on another host
needs to be accessible on this machine before the reader can use it. [Claude
Code session storage](https://code.claude.com/docs/en/how-claude-code-works#work-with-sessions)

Use the emitted `source_id` for the same complete message. In Codex, a logged
turn ID and message digest use the same ID format as live hook capture. If a
source is already saved, keep its existing evidence and cite the same verbatim
passage. An excerpt with a different stored text needs its own stable ID tied
to the original message and span. Keep private excerpts outside version control.

## Use the existing LoreGraph tools

Prefer the connected MCP server for `recall`, `modules`, `topics`, `inspect`,
`remember`, `revise`, and proposal review. For CLI calls, use the LoreGraph
checkout and the env file already configured for this repository. `doctor`
checks that the selected connection and schema work. See the project's local
setup instructions when a dedicated graph needs to be initialized.

```sh
export LOREGRAPH_ENV_FILE=/absolute/path/to/repository-memory.env
uv run loregraph doctor
uv run loregraph module list
uv run loregraph topic list
uv run loregraph remember-json /private/path/learning.json
uv run loregraph revise-json LEARNING_ID /private/path/revision.json
```

An inferred candidate can be submitted with `propose` or
`import-excerpt FILE --queue-only`. Use the existing extraction and proposal
review workflow only where the selected evidence can be processed by the
configured provider. Prefer direct saves of clear standing decisions when
the session already supplies enough evidence.

## Complete the consolidation pass

Run these against the same environment as the import.

```sh
uv run loregraph consolidation scan --limit 20
uv run loregraph consolidation process COMPARISON_ID
uv run loregraph consolidation list
```

Process the IDs returned by the scan sequentially. A cold graph with too few
related rules can return an empty list. For a larger run, scan again in bounded
batches up to the agreed scope. If the user wants the whole existing queue
processed, `uv run loregraph consolidation worker --drain` discovers and
processes work until the queue is empty. Keep decisions can complete
automatically. Review the resulting comparison before accepting a merge,
supersession, exception, conflict, or retirement.
