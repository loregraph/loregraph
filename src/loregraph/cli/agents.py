"""Install personal instructions and the everyday skill independently of MCP."""

import os
import re
from enum import StrEnum
from pathlib import Path

import typer

from loregraph.resources import SKILLS_DIR


class Agent(StrEnum):
    CODEX = "codex"
    CLAUDE = "claude"
    OPENCODE = "opencode"


INSTRUCTIONS = """## LoreGraph

Use the `loregraph` skill when implementing or reviewing code in a repository
connected to LoreGraph. Before writing code or forming review findings, call
LoreGraph `recall` with the task and known repository-relative file paths.
Recall again if newly identified files or modules could change the guidance.

Only use the server for the current repository. If the matching connection
fails, report what you could not retrieve and continue with repository context.
Follow the skill for interpreting guidance and recording durable feedback.
"""


def setup_agent(
    agent: Agent, dry_run: bool = False, replace_skill: bool = False
) -> None:
    """Install the skill and add global instructions. Leave MCP and hooks unchanged."""
    home = Path.home()
    codex = Path(os.getenv("CODEX_HOME") or home / ".codex")
    claude = Path(os.getenv("CLAUDE_CONFIG_DIR") or home / ".claude")
    config = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config")
    rules = {
        Agent.CODEX: codex / "AGENTS.md",
        Agent.CLAUDE: claude / "CLAUDE.md",
        Agent.OPENCODE: config / "opencode" / "AGENTS.md",
    }[agent]
    override = codex / "AGENTS.override.md"
    if agent == Agent.CODEX and override.exists() and override.read_text().strip():
        rules = override
    base = claude if agent == Agent.CLAUDE else home / ".agents"
    skill = base / "skills/loregraph/SKILL.md"
    source = (SKILLS_DIR / "loregraph/SKILL.md").read_bytes()
    existing = rules.read_text() if rules.exists() else ""
    installed = skill.read_bytes() if skill.exists() else None
    if installed is not None and installed != source:
        if skill.is_symlink() or skill.parent.is_symlink():
            raise typer.BadParameter(f"Update the linked skill manually: {skill}")
        if not replace_skill:
            raise typer.BadParameter(
                f"Review {skill} before rerunning with --replace-skill."
            )

    prefix = "Would " if dry_run else ""
    if installed != source:
        if not dry_run:
            skill.parent.mkdir(parents=True, exist_ok=True)
            skill.write_bytes(source)
        typer.echo(f"{prefix}install {skill}")
    else:
        typer.echo(f"Already installed: {skill}")

    if re.search(r"^#+[ \t]+LoreGraph[ \t]*$", existing, re.I | re.M):
        typer.echo(f"Kept existing LoreGraph section: {rules}")
    else:
        if not dry_run:
            rules.parent.mkdir(parents=True, exist_ok=True)
            with rules.open("a") as stream:
                stream.write(("\n\n" if existing else "") + INSTRUCTIONS)
        typer.echo(f"{prefix}append LoreGraph instructions to {rules}")
    typer.echo(
        "Verify the repository's MCP connection and check for recall in a new session."
    )
