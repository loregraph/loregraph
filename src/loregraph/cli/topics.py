"""Manage the named topics available for learning classification."""

from typing import Annotated

import typer
from pydantic import TypeAdapter

from loregraph.cli.common import run_command, run_operations
from loregraph.learnings.models import Topic, TopicInput
from loregraph.learnings.topics import TopicStore

app = typer.Typer(help="Manage the repository's learning topics.")


@app.command("add")
def add_topic(
    name: str,
    description: Annotated[
        str | None, typer.Option(help="Which learnings this topic covers.")
    ] = None,
) -> None:
    """Add a named topic or show its existing record."""
    topic = run_command(
        lambda database: TopicStore(database).add(
            TopicInput(name=name, description=description)
        )
    )
    typer.echo(topic.model_dump_json(indent=2))


@app.command("list")
def list_topics() -> None:
    """List the topics available in this repository."""
    adapter = TypeAdapter(list[Topic])
    topics = run_operations(lambda operations: operations.call("topics", adapter))
    typer.echo(adapter.dump_json(topics, indent=2).decode())
