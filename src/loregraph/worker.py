"""One separate worker process; no database threads or in-process worker pools."""

import asyncio
import signal
import sys
import time
from datetime import UTC, datetime

from cronsim import CronSim

from loregraph.consolidation.store import ConsolidationStore
from loregraph.errors import LearningError
from loregraph.proposals.store import ProposalStore


async def run_worker(
    store: ProposalStore | ConsolidationStore,
    *,
    once: bool = False,
    drain: bool = False,
) -> None:
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    if task is not None:
        loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        schedule = (
            store.database.settings.consolidation_schedule
            if isinstance(store, ConsolidationStore)
            else None
        )
        if not schedule or once or drain:
            await _work(store, once=once, drain=drain)
            return
        while True:
            now = datetime.now(UTC)
            next_run = next(CronSim(schedule, now))
            print(f"Next consolidation run: {next_run.isoformat()}", flush=True)
            await asyncio.sleep((next_run - now).total_seconds())
            await _work(store, once=False, drain=True)
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


async def _work(
    store: ProposalStore | ConsolidationStore, *, once: bool, drain: bool
) -> None:
    next_scan = float("-inf")
    while True:
        if isinstance(store, ConsolidationStore) and time.monotonic() >= next_scan:
            await store.scan(all_batches=drain)
            next_scan = float("inf") if drain else time.monotonic() + 60
        job_id = await store.next_job()
        if job_id is None:
            if once or drain:
                return
            await asyncio.sleep(5)
            continue
        try:
            job = await store.process(job_id, automatic=True)
            print(f"{job.id} {job.status}", flush=True)
        except LearningError as exc:
            print(f"{job_id}: {exc}", file=sys.stderr, flush=True)
        if once:
            return
