"""Run Codex with LoreGraph memory and handle its hook events."""

import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from loregraph.harness import launch
from loregraph.hooks import bounded_event, hook_json
from loregraph.operations import open_operations

app = typer.Typer()


@app.command("hook")
def hook(
    env_file: Annotated[Path, typer.Option()],
    repo_root: Annotated[Path, typer.Option()],
    capture: bool = False,
) -> None:
    """Handle one Codex JSON event on stdin; errors never block the coding task."""
    try:
        raw = sys.stdin.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Event exceeds input limit.")
        event = json.loads(raw)
        if not isinstance(event, dict):
            raise ValueError("Expected an event object.")
        result = asyncio.run(_handle(event, env_file, repo_root, capture=capture))
    except Exception as exc:
        # Never echo event contents, credentials, or a traceback into the coding session.
        typer.echo(
            f"LoreGraph hook skipped ({type(exc).__name__}); run loregraph doctor if this persists.",
            err=True,
        )
        result = {}
    typer.echo(hook_json(result))


async def _handle(
    event: dict[str, Any], env_file: Path, repo_root: Path, *, capture: bool
) -> dict[str, Any]:
    # The database connects only if the event needs capture or recall.
    async with open_operations(env_file=env_file) as operations:
        return await bounded_event(event, operations, repo_root, capture=capture)


@app.command(
    "codex", context_settings={"allow_extra_args": True, "ignore_unknown_options": True}
)
def codex_session(
    ctx: typer.Context,
    env_file: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    repo_root: Annotated[Path, typer.Option(exists=True, file_okay=False)],
    capture: Annotated[
        bool,
        typer.Option(
            help="Save user prompts for the extraction worker; off by default."
        ),
    ] = False,
) -> None:
    """Launch Codex with memory hooks and MCP, without modifying its repository."""
    raise typer.Exit(launch(repo_root, env_file, capture=capture, arguments=ctx.args))
