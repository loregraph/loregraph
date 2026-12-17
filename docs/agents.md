# Connect a coding agent

For a local connection, choose the database for the repository where your agent will work. For a shared service, use the [hosted MCP connection](hosting.md#connect-an-agent-to-a-hosted-project).

From the environment where you installed LoreGraph, run `loregraph skills-path` to find the `loregraph` and `loregraph-bootstrap` directories. Copy or link the full directory for each skill you want. The bootstrap skill includes its transcript reader and import instructions. When configuring local MCP from a wheel, use the absolute path to the `loregraph-mcp` executable in that environment.

## Connect Codex

The `loregraph-mcp` entry point exposes `recall`, `inspect`, `remember`, `revise`,
`retire`, `modules`, `topics`, `propose`, and the `proposal_*` review tools over stdio. It uses the
same database behavior as the CLI.
Use absolute paths so starting Codex from another directory does not change the
database or embedding cache.

In the target repository's trusted `.codex/config.toml`, configure:

```toml
[mcp_servers.loregraph]
command = "/absolute/path/to/loregraph/.venv/bin/loregraph-mcp"
env = { LOREGRAPH_ENV_FILE = "/absolute/path/to/project-memory.env" }
startup_timeout_sec = 30
tool_timeout_sec = 120
```

That environment file must select the database belonging to the target repository.
Set `LOREGRAPH_EMBEDDING_CACHE` to an absolute path in it. Keep credentials out of
version control. Put a copy or symlink of `skills/loregraph` in the target
repository's `.agents/skills/loregraph` directory. The skill teaches recall,
scope checks, explicit correction capture, and safe revision workflows.

Codex discovers the skill during ordinary coding work. Start a fresh session
after changing the connection. Noninteractive `codex exec` defaults to denying
approval requests; use its normal approval-review configuration when testing
memory writes. Read-only recall does not need a write approval.

See the official [Codex MCP setup](https://learn.chatgpt.com/docs/extend/mcp)
and [skill discovery](https://learn.chatgpt.com/docs/build-skills) documentation.
The current setup does not automatically capture every conversation; that is
enabled separately through the hooks below.

## Connect Claude Code

Add `loregraph` to `mcpServers` in the target repository's root `.mcp.json`.
The example assumes you cloned LoreGraph into `~/projects/loregraph` and
created its `.env` for this repository. Adjust both paths to match your
installation. Set `LOREGRAPH_EMBEDDING_CACHE` in that file to an absolute path.

```json
{
  "mcpServers": {
    "loregraph": {
      "type": "stdio",
      "command": "${HOME}/projects/loregraph/.venv/bin/loregraph-mcp",
      "env": {
        "LOREGRAPH_ENV_FILE": "${HOME}/projects/loregraph/.env"
      }
    }
  }
}
```

Commit `.mcp.json` on the target repository's shared branch. New worktrees
based on that commit inherit it. To enable an existing worktree, bring that
commit into its branch or add the same entry there. All of them use the same
graph. Keep the database credentials in the separate env file.
[Claude Code project MCP configuration](https://code.claude.com/docs/en/mcp#project-scope)

Link the LoreGraph skill once for all your Claude Code worktrees:

```sh
mkdir -p ~/.claude/skills
ln -s "$(loregraph skills-path)/loregraph" ~/.claude/skills/
```

Start `claude` in a worktree of the target repository, approve the project server when prompted,
and open `/mcp` to verify that `loregraph` is connected. To try recall, ask
“Use LoreGraph to recall what to check before sending a checkout receipt.”

## Seed a graph from previous sessions

Install the [bootstrap skill](../skills/loregraph-bootstrap/SKILL.md) alongside
the [everyday skill](../skills/loregraph/SKILL.md). From the target repository,
run `$loregraph-bootstrap` in Codex or `/loregraph-bootstrap` in Claude Code.
Ask for a preview to inspect candidate corrections before saving them. You can
supply a date range or session list. The skill defaults to the past 30 days and
can widen its search to 90 days for variety.

## Capture and recall through Codex hooks

Run Codex with the memory connection for one repository without adding files to
that checkout:

```sh
uv run loregraph codex --repo-root /path/to/project \
  --env-file /path/to/project-memory.env
```

Install `skills/loregraph` in that repository's `.agents/skills/loregraph` or,
to keep its checkout untouched, your personal `~/.agents/skills/loregraph`.
Use a copy or a symlink. The skill only applies when the matching LoreGraph
connection is available. In Codex, open `/hooks` to review and trust the local
hook definition. The launcher preserves the normal hook trust and sandbox rules.
Codex loads hooks from active configuration layers together; see its
[hook documentation](https://learn.chatgpt.com/docs/hooks).

By default the launcher retrieves context without capturing prompts. To save
user prompts for proposal extraction, add `--capture`. Then run a separate worker
with the same database configuration:

```sh
LOREGRAPH_ENV_FILE=/path/to/project-memory.env uv run loregraph worker
```

The worker sends queued excerpts to the extraction provider. Run one worker
initially. `worker --once` handles one available job; `worker --drain` handles
currently available jobs then exits. Failed jobs wait 30 seconds before retry,
with three automatic attempts. An interrupted job can resume after its
three-minute lease expires. If the last attempt expires, the next worker poll
marks the job `failed` and records the reason. Use `job process <id>` to retry it.
Nothing is accepted automatically.

When Codex supplies a transcript path, capture also saves up to four preceding
user/assistant messages within 12,000 characters. It reads a bounded transcript
tail and omits injected instruction wrappers. Missing transcript context does
not prevent capturing the correction. Selected excerpts can provide context
explicitly when the surrounding implementation needs more explanation.

Hooks recall at prompt submission and after supported shell, patch, and file-read
events reveal paths. Patch headers identify added, updated, deleted, and moved
files relative to the event's working directory. A move checks both paths.
Hooks return matched warnings and omission counts even when a full learning
cannot fit within the 4,000-character budget. Path
discovery uses recognizable paths in event inputs. The prompt hook sends the
task and any paths it finds. Later file events send paths alone. An agent
can recall again with the task, newly identified paths and relevant catalog
topics. LoreGraph resolves module membership from those paths. Git identity checks allow
worktrees of the configured repository and exclude unrelated repositories.
Hook errors leave coding unblocked. Oversized prompts are skipped with a message.

Pass Codex arguments after `--`, for example `... -- exec --approve-for-me
"Implement the change"`. Captured user prompts go through proposal review;
the skill avoids saving the same correction again through `remember`.
