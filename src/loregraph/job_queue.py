"""Claim, lease, and finish work in both Neo4j queues."""

from collections.abc import AsyncGenerator, Awaitable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, LiteralString, Protocol
from uuid import UUID

from neo4j import AsyncManagedTransaction
from pydantic import ValidationError

from loregraph.db import Database
from loregraph.errors import (
    LearningConflict,
    LearningError,
    LearningNotFound,
    ProviderError,
)


class JobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


LEASE_SECONDS = 180
MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 30
MAX_ERROR_CHARS = 2000
QueueLabel = Literal["ExtractionJob", "Consolidation"]
QUEUE_NAMES: dict[QueueLabel, str] = {
    "ExtractionJob": "Extraction job",
    "Consolidation": "Consolidation",
}

# A comparison only applies while both pinned revisions are still in recall.
CURRENT_PAIR: LiteralString = "COUNT { (j)-[:COMPARES]->(:SearchableRevision) } = 2"


class LeasedJob(Protocol):
    status: JobStatus
    attempts: int
    lease_until: datetime | None


async def next_job(database: Database, label: QueueLabel) -> UUID | None:
    async def select(tx: AsyncManagedTransaction) -> UUID | None:
        now = datetime.now(UTC)
        expired = await tx.run(
            f"MATCH (j:{label} {{status: $processing}}) "
            "WHERE j.attempts >= $max AND j.lease_until <= $now "
            "WITH j ORDER BY j.id SET j._lock = true REMOVE j._lock RETURN j.id AS id",
            processing=JobStatus.PROCESSING.value,
            max=MAX_ATTEMPTS,
            now=now,
        )
        ids = [row["id"] for row in await expired.data()]
        if ids:
            # Re-read after acquiring the locks: another worker may have finished
            # or an operator may have retried a job while this poll was waiting.
            await (
                await tx.run(
                    f"UNWIND $ids AS id MATCH (j:{label} {{id: id, status: $processing}}) "
                    "WHERE j.attempts >= $max AND j.lease_until <= $now "
                    "SET j.status = $failed, j.updated_at = $now, "
                    "j.error = 'The final attempt expired before the worker finished.' "
                    "REMOVE j.lease_until, j.token",
                    ids=ids,
                    processing=JobStatus.PROCESSING.value,
                    failed=JobStatus.FAILED.value,
                    max=MAX_ATTEMPTS,
                    now=now,
                )
            ).consume()
        current = f"AND {CURRENT_PAIR} " if label == "Consolidation" else ""
        result = await tx.run(
            f"MATCH (j:{label}) WHERE j.attempts < $max AND (j.status = $pending OR "
            "(j.status = $processing AND j.lease_until <= $now) OR "
            "(j.status = $failed AND j.updated_at <= $retry)) "
            f"{current}RETURN j.id AS id ORDER BY j.created_at, j.id LIMIT 1",
            pending=JobStatus.PENDING.value,
            processing=JobStatus.PROCESSING.value,
            failed=JobStatus.FAILED.value,
            max=MAX_ATTEMPTS,
            now=now,
            retry=now - timedelta(seconds=RETRY_DELAY_SECONDS),
        )
        row = await result.single()
        return UUID(row["id"]) if row else None

    async with database.session() as session:
        return await session.execute_write(select)


async def lock_job(tx: AsyncManagedTransaction, label: QueueLabel, job_id: str) -> None:
    result = await tx.run(
        f"MATCH (j:{label} {{id: $id}}) SET j._lock = true REMOVE j._lock RETURN j.id",
        id=job_id,
    )
    if await result.single() is None:
        raise LearningNotFound(f"{QUEUE_NAMES[label]} {job_id} was not found.")


def ensure_claimable(job: LeasedJob, now: datetime, *, automatic: bool) -> None:
    if automatic and job.attempts >= MAX_ATTEMPTS:
        raise LearningConflict("This job has exhausted its automatic attempts.")
    if job.status == JobStatus.PROCESSING and job.lease_until and job.lease_until > now:
        raise LearningConflict(
            "Another worker is processing this job. Retry after its lease expires."
        )


async def claim_job(
    tx: AsyncManagedTransaction,
    label: QueueLabel,
    job_id: str,
    token: str,
    now: datetime,
) -> None:
    """Lease a locked job to the worker holding `token`."""
    result = await tx.run(
        f"MATCH (j:{label} {{id: $id}}) SET j.status = $status, j.token = $token, "
        "j.lease_until = $lease_until, j.attempts = j.attempts + 1, j.updated_at = $now "
        "REMOVE j.error",
        id=job_id,
        status=JobStatus.PROCESSING.value,
        token=token,
        lease_until=now + timedelta(seconds=LEASE_SECONDS),
        now=now,
    )
    await result.consume()


async def ensure_owner(
    tx: AsyncManagedTransaction, label: QueueLabel, job_id: str, token: str
) -> None:
    await lock_job(tx, label, job_id)
    result = await tx.run(
        f"MATCH (j:{label} {{id: $id}}) RETURN j.token AS token, j.status AS status",
        id=job_id,
    )
    row = await result.single(strict=True)
    if row["token"] != token or row["status"] != JobStatus.PROCESSING:
        raise LearningConflict("Another worker owns this job now; discard this result.")


async def complete_job(
    tx: AsyncManagedTransaction,
    label: QueueLabel,
    job_id: str,
    now: datetime,
    results: dict[str, Any],
) -> None:
    """Mark an owned job completed and store its results; null values are removed."""
    result = await tx.run(
        f"MATCH (j:{label} {{id: $id}}) SET j += $results, j.status = $status, "
        "j.updated_at = $now REMOVE j.token, j.lease_until, j.error",
        id=job_id,
        results=results,
        status=JobStatus.COMPLETED.value,
        now=now,
    )
    await result.consume()


async def fail_job(
    tx: AsyncManagedTransaction,
    label: QueueLabel,
    job_id: str,
    token: str,
    error: str,
    now: datetime,
) -> None:
    # A stale worker must never mark the new owner's job as failed.
    await lock_job(tx, label, job_id)
    result = await tx.run(
        f"MATCH (j:{label} {{id: $id}}) WHERE j.token = $token "
        "SET j.status = $status, j.error = $error, j.updated_at = $now "
        "REMOVE j.token, j.lease_until",
        id=job_id,
        token=token,
        status=JobStatus.FAILED.value,
        error=error[:MAX_ERROR_CHARS],
        now=now,
    )
    await result.consume()


async def call_provider[T](analysis: Awaitable[T]) -> T:
    """Only an explicitly safe diagnostic can cross the provider boundary."""
    try:
        return await analysis
    except ProviderError:
        raise
    except TimeoutError:
        raise ProviderError(
            "The analysis provider timed out. Check availability and retry the saved job."
        ) from None
    except Exception:
        raise ProviderError(
            "The analysis provider failed. Check the worker’s provider configuration and retry the saved job."
        ) from None


@asynccontextmanager
async def record_job_failure(
    database: Database, label: QueueLabel, job_id: UUID, token: str
) -> AsyncGenerator[None]:
    try:
        yield
    except Exception as exc:
        if isinstance(exc, LearningNotFound):
            # A missing reference can include an arbitrary provider-supplied name.
            error = LearningNotFound(
                "The job references missing graph data. Check its evidence, targets and scopes."
            )
        elif isinstance(exc, LearningError):
            error = exc
        elif isinstance(exc, ValidationError):
            error = LearningError(
                "LoreGraph could not validate the job data. Inspect the saved job before retrying."
            )
        else:
            error = LearningError(
                "The worker could not finish the job. Check database connectivity and the worker configuration before retrying."
            )
        async with database.session() as session:
            await session.execute_write(
                fail_job, label, str(job_id), token, str(error), datetime.now(UTC)
            )
        command = "job" if label == "ExtractionJob" else "consolidation"
        raise type(error)(
            f"{error} Inspect with `loregraph {command} inspect {job_id}`."
        ) from None
