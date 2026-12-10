"""Check and initialize the repository's database."""

import typer
from pydantic import TypeAdapter

from loregraph.actors import Actor
from loregraph.cli.common import run_operations, run_setup
from loregraph.db import initialize_schema

app = typer.Typer()
schema_app = typer.Typer(help="Initialize the LoreGraph database schema.")
app.add_typer(schema_app, name="schema")


@app.command()
def doctor() -> None:
    """Check connectivity and required constraints without changing the database."""
    run_operations(lambda ops: ops.check())
    typer.echo("OK: LoreGraph is reachable.")


@schema_app.command("init")
def schema_init() -> None:
    """Create missing constraints and wait for their indexes to become available."""
    run_setup(initialize_schema)
    typer.echo("Schema ready: unique record IDs are enforced; indexes are online.")


@app.command()
def actors() -> None:
    """List the actor IDs, names, and types recorded in this repository."""

    adapter = TypeAdapter(list[Actor])
    actors = run_operations(lambda ops: ops.call("actor_list", adapter))
    typer.echo(adapter.dump_json(actors, indent=2).decode())
