"""Define named modules that guidance can be scoped to."""

from typing import Annotated

import typer
from pydantic import TypeAdapter

from loregraph.cli.common import run_command, run_operations
from loregraph.learnings.models import ModuleInput
from loregraph.learnings.scopes import ModuleStore

app = typer.Typer(help="Define named modules using repository-relative globs.")


@app.command("set")
def module_set(
    name: str,
    glob: Annotated[
        list[str],
        typer.Option("--glob", help="Full-path pattern; repeat for more patterns."),
    ],
) -> None:
    """Create a module or replace its patterns; quote globs to avoid shell expansion."""
    result = run_command(
        lambda database: ModuleStore(database).set(
            ModuleInput(name=name, patterns=tuple(glob))
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command("list")
def module_list() -> None:
    """Show the current module definitions."""
    result = run_operations(
        lambda ops: ops.call("modules", TypeAdapter(list[ModuleInput]))
    )
    typer.echo(TypeAdapter(list[ModuleInput]).dump_json(result, indent=2).decode())
