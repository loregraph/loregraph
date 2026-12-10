"""Capture evidence, run extraction, and review the proposals it produces."""

import asyncio
from contextlib import suppress
from typing import Annotated
from uuid import UUID

import typer
from pydantic import TypeAdapter

from loregraph.cli.common import JsonFile, run_command, run_operations
from loregraph.job_queue import JobStatus
from loregraph.learnings.models import EvidenceInput
from loregraph.operations import Operations
from loregraph.proposals.models import ExtractionJob, Proposal, ProposalEdit
from loregraph.proposals.store import ProposalStore
from loregraph.reviews import ReviewRequest, ReviewStatus
from loregraph.worker import run_worker

app = typer.Typer()
proposal_app = typer.Typer(help="Review extracted guidance before it becomes active.")
app.add_typer(proposal_app, name="proposal")
job_app = typer.Typer(help="Inspect and retry saved extraction work.")
app.add_typer(job_app, name="job")


@app.command("import-excerpt")
def import_excerpt(
    path: JsonFile,
    queue_only: Annotated[
        bool, typer.Option(help="Save evidence for a worker to extract later.")
    ] = False,
) -> None:
    """Import an EvidenceInput JSON file; preserve it before model extraction."""

    async def save_and_extract(ops: Operations) -> ExtractionJob:
        job = await ops.call(
            "propose",
            TypeAdapter(ExtractionJob),
            evidence=EvidenceInput.model_validate_json(path.read_text()),
        )
        typer.echo(f"Saved extraction job {job.id}.", err=True)
        if queue_only or ops.local_graph is None:
            return job
        graph = ops.local_graph
        return await ProposalStore(graph.database, embedder=graph.embedder).process(
            job.id
        )

    typer.echo(run_operations(save_and_extract).model_dump_json(indent=2))


@app.command()
def worker(once: bool = False, drain: bool = False) -> None:
    """Process captured excerpts in this separate process; normally run one worker."""
    with suppress(KeyboardInterrupt, asyncio.CancelledError):
        run_command(
            lambda database: run_worker(ProposalStore(database), once=once, drain=drain)
        )


@job_app.command("inspect")
def inspect_job(job_id: UUID) -> None:
    """Show original evidence and extraction status, including failures."""
    result = run_operations(
        lambda ops: ops.call("job_inspect", TypeAdapter(ExtractionJob), job_id=job_id)
    )
    typer.echo(result.model_dump_json(indent=2))


@job_app.command("process")
def process_job(job_id: UUID) -> None:
    """Extract an imported excerpt, retry a failure, or return a completed job."""
    result = run_command(lambda database: ProposalStore(database).process(job_id))
    typer.echo(result.model_dump_json(indent=2))


@job_app.command("list")
def list_jobs(status: JobStatus | None = None) -> None:
    """Show captured excerpts and pending, failed, or completed work."""
    jobs = run_operations(
        lambda ops: ops.call(
            "job_list", TypeAdapter(list[ExtractionJob]), status=status
        )
    )
    typer.echo(TypeAdapter(list[ExtractionJob]).dump_json(jobs, indent=2).decode())


@proposal_app.command("list")
def list_proposals(
    status: ReviewStatus = ReviewStatus.PENDING,
    job_id: UUID | None = None,
) -> None:
    """List proposals and original evidence for review."""
    result = run_operations(
        lambda ops: ops.call(
            "proposal_list", TypeAdapter(list[Proposal]), status=status, job_id=job_id
        )
    )
    typer.echo(TypeAdapter(list[Proposal]).dump_json(result, indent=2).decode())


@proposal_app.command("inspect")
def inspect_proposal(proposal_id: UUID) -> None:
    """Show current and originally extracted guidance, evidence, and review state."""
    result = run_operations(
        lambda ops: ops.call(
            "proposal_inspect", TypeAdapter(Proposal), proposal_id=proposal_id
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@proposal_app.command("edit")
def edit_proposal(proposal_id: UUID, path: JsonFile) -> None:
    """Apply a ProposalEdit JSON file with expected_version and complete content."""
    result = run_operations(
        lambda ops: ops.call(
            "proposal_edit",
            TypeAdapter(Proposal),
            proposal_id=proposal_id,
            request=ProposalEdit.model_validate_json(path.read_text()),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@proposal_app.command("accept")
def accept_proposal(
    proposal_id: UUID,
    expected_version: Annotated[int, typer.Option(min=1)],
    reason: str,
) -> None:
    """Activate reviewed guidance atomically; keep evidence and original extraction."""
    result = run_operations(
        lambda ops: ops.call(
            "proposal_accept",
            TypeAdapter(Proposal),
            proposal_id=proposal_id,
            request=ReviewRequest(expected_version=expected_version, reason=reason),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@proposal_app.command("dismiss")
def dismiss_proposal(
    proposal_id: UUID,
    expected_version: Annotated[int, typer.Option(min=1)],
    reason: str,
) -> None:
    """Reject a proposal while retaining its source and review reason."""
    result = run_operations(
        lambda ops: ops.call(
            "proposal_dismiss",
            TypeAdapter(Proposal),
            proposal_id=proposal_id,
            request=ReviewRequest(expected_version=expected_version, reason=reason),
        )
    )
    typer.echo(result.model_dump_json(indent=2))
