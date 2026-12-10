"""Compare accepted learnings and review the resulting consolidation decisions."""

import asyncio
import json
from contextlib import suppress
from typing import Annotated
from uuid import UUID

import typer
from pydantic import TypeAdapter

from loregraph.cli.common import JsonFile, run_command, run_operations
from loregraph.consolidation.models import Consolidation, ConsolidationEdit
from loregraph.consolidation.store import ConsolidationStore
from loregraph.reviews import ReviewRequest, ReviewStatus
from loregraph.worker import run_worker

app = typer.Typer(help="Compare accepted rules and review consolidation decisions.")


@app.command("scan")
def consolidation_scan(
    limit: Annotated[int, typer.Option(min=1, max=100)] = 20,
) -> None:
    """Queue candidate revision pairs locally; no model call or guidance changes."""
    ids = run_operations(
        lambda ops: ops.call("consolidation_scan", TypeAdapter(list[UUID]), limit=limit)
    )
    typer.echo(json.dumps([str(identifier) for identifier in ids], indent=2))


@app.command("list")
def consolidation_list(status: ReviewStatus | None = None) -> None:
    """List comparisons by review status; omit --status to include queued and kept pairs."""
    result = run_operations(
        lambda ops: ops.call(
            "consolidation_list", TypeAdapter(list[Consolidation]), status=status
        )
    )
    typer.echo(TypeAdapter(list[Consolidation]).dump_json(result, indent=2).decode())


@app.command("inspect")
def consolidation_inspect(identifier: UUID) -> None:
    """Show both pinned revisions, their evidence, and the proposed decision."""
    result = run_operations(
        lambda ops: ops.call(
            "consolidation_inspect", TypeAdapter(Consolidation), identifier=identifier
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command("process")
def consolidation_process(identifier: UUID) -> None:
    """Send one saved pair to the configured model for a reviewable decision."""
    result = run_command(
        lambda database: ConsolidationStore(database).process(identifier)
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command("edit")
def consolidation_edit(identifier: UUID, path: JsonFile) -> None:
    """Replace a decision with a ConsolidationEdit JSON file and its expected_version."""
    result = run_operations(
        lambda ops: ops.call(
            "consolidation_edit",
            TypeAdapter(Consolidation),
            identifier=identifier,
            request=ConsolidationEdit.model_validate_json(path.read_text()),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command("accept")
def consolidation_accept(
    identifier: UUID, expected_version: Annotated[int, typer.Option(min=1)], reason: str
) -> None:
    """Apply a reviewed decision atomically after checking both input revisions."""
    result = run_operations(
        lambda ops: ops.call(
            "consolidation_accept",
            TypeAdapter(Consolidation),
            identifier=identifier,
            request=ReviewRequest(expected_version=expected_version, reason=reason),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command("dismiss")
def consolidation_dismiss(
    identifier: UUID, expected_version: Annotated[int, typer.Option(min=1)], reason: str
) -> None:
    """Reject a decision without changing active guidance."""
    result = run_operations(
        lambda ops: ops.call(
            "consolidation_dismiss",
            TypeAdapter(Consolidation),
            identifier=identifier,
            request=ReviewRequest(expected_version=expected_version, reason=reason),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@app.command("worker")
def consolidation_worker(once: bool = False, drain: bool = False) -> None:
    """Run continuously or on LOREGRAPH_CONSOLIDATION_SCHEDULE (UTC). --once and --drain run now."""
    with suppress(KeyboardInterrupt, asyncio.CancelledError):
        run_command(
            lambda database: run_worker(
                ConsolidationStore(database), once=once, drain=drain
            )
        )
