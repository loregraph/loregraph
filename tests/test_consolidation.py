import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastmcp import Client
from pydantic import ValidationError

import loregraph.consolidation.store as consolidation_module
import loregraph.worker as worker_module
from loregraph.consolidation.models import ConsolidationDecision, ConsolidationEdit
from loregraph.consolidation.store import ConsolidationStore
from loregraph.errors import LearningConflict, LearningError
from loregraph.job_queue import JobStatus
from loregraph.learnings.models import (
    EvidenceInput,
    EvidenceReference,
    GuidanceContent,
    LearningScope,
    RecallInput,
    RememberInput,
    ReviseInput,
)
from loregraph.learnings.store import LearningStore
from loregraph.proposals.store import ProposalStore
from loregraph.reviews import ReviewRequest, ReviewStatus
from loregraph.server import create_server
from loregraph.worker import run_worker


def test_scheduled_worker_waits_before_draining_and_manual_runs_start_now(
    store: LearningStore, run, monkeypatch
) -> None:
    maintenance = ConsolidationStore(store.database)
    monkeypatch.setattr(store.database.settings, "consolidation_schedule", "* * * * *")
    scan = AsyncMock(return_value=[])
    poll = AsyncMock(return_value=None)
    monkeypatch.setattr(maintenance, "scan", scan)
    monkeypatch.setattr(maintenance, "next_job", poll)

    async def wait(delay):
        assert 0 < delay <= 60
        if scan.await_count:
            raise asyncio.CancelledError
        poll.assert_not_awaited()

    monkeypatch.setattr(worker_module.asyncio, "sleep", wait)
    with pytest.raises(asyncio.CancelledError):
        run(run_worker(maintenance))
    scan.assert_awaited_once_with(all_batches=True)
    poll.assert_awaited_once()

    for options, all_batches in [({"once": True}, False), ({"drain": True}, True)]:
        scan.reset_mock()
        run(run_worker(maintenance, **options))
        scan.assert_awaited_once_with(all_batches=all_batches)


class ControlledConsolidator:
    def __init__(self, action="keep"):
        self.action = action
        self.calls = 0
        self.fail = False

    async def compare(self, sources, modules):
        self.calls += 1
        if self.fail:
            raise RuntimeError("PRIVATE_PROVIDER_DETAIL")
        if self.action == "retire":
            return ConsolidationDecision(
                action="retire",
                reason="Both inputs only describe the implementation requested for one feature.",
                retire_targets=tuple(source.target for source in sources),
            )
        if self.action in ("keep", "conflict"):
            return ConsolidationDecision(
                action=self.action,
                reason="The rules have incompatible conditions."
                if self.action == "conflict"
                else "Different decisions.",
            )
        target, other = sources
        content = GuidanceContent(
            **target.content.model_dump(include=set(GuidanceContent.model_fields))
        )
        field = "exception_to" if self.action == "exception" else "supersedes"
        content = content.model_copy(update={field: (other.target,)})
        return ConsolidationDecision(
            action=self.action,
            reason="Same condition and decision.",
            target=target.target,
            content=content,
            citations=tuple(
                EvidenceReference(
                    source_id=c.evidence.source_id, quote=c.quote, stance=c.stance
                )
                for s in sources
                for c in s.content.citations
            ),
        )


async def pair(store):
    first = await store.remember(
        RememberInput(
            guidance="Use jobs for database work.",
            evidence=EvidenceInput(
                source_id="consolidation:first", text="Use jobs for database work."
            ),
        ),
        actor=None,
    )
    second = await store.remember(
        RememberInput(
            guidance="Use jobs for database work.",
            evidence=EvidenceInput(
                source_id="consolidation:second", text="Database work belongs in jobs."
            ),
        ),
        actor=None,
    )
    return first, second


@pytest.mark.parametrize("accept", [True, False])
def test_mcp_consolidation_review(store: LearningStore, run, accept: bool) -> None:
    async def scenario() -> None:
        await pair(store)
        worker = ConsolidationStore(
            store.database, ControlledConsolidator("merge"), store.embedder
        )
        async with Client(create_server(store)) as client:
            queued = await client.call_tool("consolidation_scan", {})
            (identifier,) = queued.data
            await worker.process(identifier)
            pending = await client.call_tool("consolidation_list", {})
            assert pending.data[0].id == identifier
            key = {"identifier": str(identifier)}
            inspected = await client.call_tool("consolidation_inspect", key)
            edited = await client.call_tool(
                "consolidation_edit",
                {
                    **key,
                    "request": {
                        "expected_version": inspected.data.version,
                        "decision": {
                            "action": "conflict",
                            "reason": "Incompatible rules.",
                        },
                    },
                },
            )
            args = {
                **key,
                "request": {
                    "expected_version": edited.data.version,
                    "reason": "Reviewed both rules.",
                },
            }
            if accept:
                result = await client.call_tool("consolidation_accept", args)
                assert result.data.review_status == "accepted"
            else:
                result = await client.call_tool("consolidation_dismiss", args)
                assert result.data.review_status == "dismissed"
            assert (await client.call_tool("consolidation_list", {})).data == []

    run(scenario())


@pytest.mark.parametrize("reviewed", [False, True])
def test_new_prompt_discards_unreviewed_pairs_and_preserves_human_reviews(
    store: LearningStore, run, monkeypatch, reviewed: bool
) -> None:
    async def scenario():
        await pair(store)
        comparisons = ConsolidationStore(
            store.database, ControlledConsolidator("merge"), store.embedder
        )
        version = consolidation_module.SCAN_VERSION
        monkeypatch.setattr(consolidation_module, "SCAN_VERSION", version - 1)
        old_id = (await comparisons.scan())[0]
        await comparisons.process(old_id)
        if reviewed:
            await comparisons.review(
                old_id,
                ReviewRequest(expected_version=1, reason="Distinct rules."),
                accept=False,
                actor=None,
            )
        async with store.database.session() as session:
            await (
                await session.run("MATCH (c:Consolidation) REMOVE c.prompt_version")
            ).consume()
        monkeypatch.setattr(consolidation_module, "SCAN_VERSION", version)
        new_ids = await comparisons.scan()
        assert await comparisons.list(ReviewStatus.PENDING) == []
        if reviewed:
            assert new_ids == []
            assert (
                await comparisons.inspect(old_id)
            ).review_status == ReviewStatus.DISMISSED
        else:
            assert len(new_ids) == 1 and new_ids[0] != old_id
            with pytest.raises(LearningError, match="not found"):
                await comparisons.review(
                    old_id,
                    ReviewRequest(expected_version=1, reason="Stale page"),
                    accept=True,
                    actor=None,
                )
            assert (await comparisons.process(new_ids[0])).prompt_version == version
            assert (await comparisons.list(ReviewStatus.PENDING))[0].id == new_ids[0]
        assert await comparisons.scan() == []

    run(scenario())


@pytest.mark.parametrize(("count", "accept"), [(2, True), (1, True), (2, False)])
def test_retirement_requires_review_and_preserves_pinned_evidence(
    store: LearningStore, run, count: int, accept: bool
) -> None:
    async def scenario():
        await pair(store)
        maintenance = ConsolidationStore(
            store.database, ControlledConsolidator("retire"), store.embedder
        )
        item = await maintenance.process((await maintenance.scan())[0])
        assert item.review_status == ReviewStatus.PENDING
        assert len(await store.list_active()) == 2
        assert item.decision is not None
        targets = item.inputs[:count]
        invalid = targets[0].model_copy(update={"revision": targets[0].revision + 1})
        with pytest.raises(LearningError, match="pinned inputs"):
            await maintenance.edit(
                item.id,
                ConsolidationEdit(
                    expected_version=item.version,
                    decision=item.decision.model_copy(
                        update={"retire_targets": (invalid,)}
                    ),
                ),
                actor=None,
            )
        if count == 1:
            item = await maintenance.edit(
                item.id,
                ConsolidationEdit(
                    expected_version=item.version,
                    decision=item.decision.model_copy(
                        update={"retire_targets": targets}
                    ),
                ),
                actor=None,
            )
        review = ReviewRequest(
            expected_version=item.version, reason="Checked the original sources."
        )
        reviewed = await maintenance.review(item.id, review, accept=accept, actor=None)
        assert (
            await maintenance.review(item.id, review, accept=accept, actor=None)
            == reviewed
        )
        assert reviewed.sources == item.sources
        recalled = await store.recall(RecallInput(files=("app/example.py",)))
        assert {r.id for r in recalled.learnings} == {
            ref.learning_id for ref in item.inputs if not accept or ref not in targets
        }
        for source in item.sources:
            learning = await store.inspect(source.target.learning_id)
            assert learning.revisions[-1] == source.content
            if accept and source.target in targets:
                assert learning.status == "retired"

    run(scenario())


def test_consolidation_merge_preserves_sources_and_history(
    store: LearningStore,
    run,
) -> None:
    async def scenario():
        first, second = await pair(store)
        original = first.revisions[-1].citations[0]
        first = await store.revise(
            first.id,
            ReviseInput(
                expected_revision=1,
                guidance=first.revisions[-1].guidance,
                evidence=EvidenceInput(
                    source_id="consolidation:counterevidence",
                    text="Some migration database work can run inline.",
                ),
                evidence_stance="challenges",
                citations=(
                    EvidenceReference(
                        source_id=original.evidence.source_id, quote=original.quote
                    ),
                ),
            ),
            actor=None,
        )
        model = ControlledConsolidator("merge")
        maintenance = ConsolidationStore(store.database, model, store.embedder)
        queued = await maintenance.scan(limit=1, all_batches=True)
        assert len(queued) == 1
        assert await maintenance.scan() == []
        await run_worker(maintenance, once=True)
        item = await maintenance.inspect(queued[0])
        assert item.review_status == ReviewStatus.PENDING
        assert len(await store.list_active()) == 2  # No model side effects.
        assert item.decision is not None and item.decision.target is not None
        with pytest.raises(LearningError, match="preserve evidence stances"):
            await maintenance.edit(
                item.id,
                ConsolidationEdit(
                    expected_version=1,
                    decision=item.decision.model_copy(
                        update={
                            "citations": tuple(
                                c.model_copy(update={"stance": "supports"})
                                for c in item.decision.citations
                            )
                        }
                    ),
                ),
                actor=None,
            )
        request = ReviewRequest(
            expected_version=1, reason="Reviewed both sources and conditions."
        )
        accepted = await maintenance.review(item.id, request, accept=True, actor=None)
        assert (
            await maintenance.review(item.id, request, accept=True, actor=None)
            == accepted
        )
        remaining = await store.list_active()
        assert len(remaining) == 1
        assert remaining[0].supporting_sources == 2
        assert remaining[0].challenging_sources == 1
        for original in (first, second):
            inspected = await store.inspect(original.id)
            assert inspected.revisions[0] == original.revisions[0]
        await maintenance.scan()  # Superseded input is not compared again.
        assert await maintenance.next_job() is None
        assert model.calls == 1

    run(scenario())


@pytest.mark.parametrize("accept", [True, False])
def test_consolidation_replacement_requires_acceptance(
    store: LearningStore, run, accept: bool
) -> None:
    async def scenario():
        await pair(store)
        maintenance = ConsolidationStore(
            store.database, ControlledConsolidator("supersede"), store.embedder
        )
        identifier = (await maintenance.scan())[0]
        item = await maintenance.process(identifier)
        reviewed = await maintenance.review(
            identifier,
            ReviewRequest(
                expected_version=item.version, reason="Reviewed replacement."
            ),
            accept=accept,
            actor=None,
        )
        assert reviewed.review_status == (
            ReviewStatus.ACCEPTED if accept else ReviewStatus.DISMISSED
        )
        assert len(await store.list_active()) == (1 if accept else 2)
        assert await maintenance.next_job() is None

    run(scenario())


def test_stale_consolidation_cannot_rewrite_inputs(store: LearningStore, run) -> None:
    async def scenario():
        first, second = await pair(store)
        maintenance = ConsolidationStore(
            store.database, ControlledConsolidator("merge"), store.embedder
        )
        identifier = (await maintenance.scan())[0]
        item = await maintenance.process(identifier)
        await store.revise(
            second.id,
            ReviseInput(
                expected_revision=1,
                guidance="Only use jobs in production.",
                evidence=EvidenceInput(
                    source_id="consolidation:changed",
                    text="Only production needs jobs.",
                ),
            ),
            actor=None,
        )
        with pytest.raises(LearningConflict, match="input revision changed"):
            await maintenance.review(
                item.id,
                ReviewRequest(expected_version=1, reason="Accept."),
                accept=True,
                actor=None,
            )
        assert (await store.inspect(first.id)).current_revision == 1
        assert (await store.inspect(second.id)).current_revision == 2
        assert len(await store.list_active()) == 2
        assert (
            await maintenance.inspect(identifier)
        ).review_status == ReviewStatus.PENDING
        new_pairs = await maintenance.scan()
        assert len(new_pairs) == 1 and new_pairs[0] != identifier

    run(scenario())


def test_conflict_surfaces_both_claims_and_expires_on_revision(
    store: LearningStore,
    run,
    monkeypatch,
) -> None:
    async def scenario():
        first, second = await pair(store)
        maintenance = ConsolidationStore(
            store.database, ControlledConsolidator("conflict"), store.embedder
        )
        identifier = (await maintenance.scan())[0]
        await maintenance.process(identifier)
        await maintenance.review(
            identifier,
            ReviewRequest(expected_version=1, reason="Requires a decision."),
            accept=True,
            actor=None,
        )
        result = await store.recall(
            RecallInput(files=("app/worker.py",), limit=1, max_chars=6000)
        )
        assert len(result.learnings) == 1
        assert len(result.conflicts) == 1
        assert {r.learning_id for r in result.conflicts[0].inputs} == {
            first.id,
            second.id,
        }
        assert len(result.conflicts[0].guidance) == 2
        monkeypatch.setattr(
            store.embedder, "query", lambda text: [0.0, 1.0] + [0.0] * 382
        )
        unrelated = await store.recall(
            RecallInput(files=("app/worker.py",), query="Correct the copyright notice.")
        )
        assert unrelated.learnings == []
        assert unrelated.conflicts == result.conflicts
        await store.revise(
            first.id,
            ReviseInput(
                expected_revision=1,
                guidance="Confirmed rule.",
                evidence=EvidenceInput(
                    source_id="consolidation:resolved", text="Confirmed rule."
                ),
            ),
            actor=None,
        )
        assert not (await store.recall(RecallInput(files=("app/worker.py",)))).conflicts

    run(scenario())


def test_exception_and_incoming_exception_protection(store: LearningStore, run) -> None:
    async def scenario():
        await pair(store)
        maintenance = ConsolidationStore(
            store.database, ControlledConsolidator(), store.embedder
        )
        identifier = (await maintenance.scan())[0]
        item = await maintenance.inspect(identifier)
        target, other = item.sources
        content = GuidanceContent(
            guidance="Inline execution is allowed for this migration.",
            scope=LearningScope(files=("db/change.py",)),
            exception_to=(other.target,),
        )
        decision = ConsolidationDecision(
            action="exception",
            reason="This migration has its own execution context.",
            target=target.target,
            content=content,
            citations=tuple(
                EvidenceReference(source_id=c.evidence.source_id, quote=c.quote)
                for c in target.content.citations
            ),
        )
        edited = await maintenance.edit(
            identifier,
            ConsolidationEdit(expected_version=1, decision=decision),
            actor=None,
        )
        await maintenance.review(
            identifier,
            ReviewRequest(
                expected_version=edited.version, reason="Reviewed exception."
            ),
            accept=True,
            actor=None,
        )
        recalled = await store.recall(RecallInput(files=("db/change.py",)))
        assert [r.id for r in recalled.learnings] == [target.target.learning_id]
        assert recalled.suppressed[0].learning == other.target
        # A third equivalent rule must not absorb the base and silently detach the exception.
        third = await store.remember(
            RememberInput(
                guidance="Use jobs for database work.",
                evidence=EvidenceInput(
                    source_id="consolidation:third", text="Use jobs for database work."
                ),
            ),
            actor=None,
        )
        await maintenance.scan()
        candidates = await maintenance.list()
        item = next(
            c
            for c in candidates
            if {r.learning_id for r in c.inputs} == {other.target.learning_id, third.id}
        )
        model = ControlledConsolidator("merge")
        decision = await model.compare(item.sources, [])
        edited = await maintenance.edit(
            item.id,
            ConsolidationEdit(expected_version=1, decision=decision),
            actor=None,
        )
        with pytest.raises(LearningConflict, match="active exception"):
            await maintenance.review(
                item.id,
                ReviewRequest(expected_version=edited.version, reason="Merge."),
                accept=True,
                actor=None,
            )
        # Revising the same base to become an exception would detach its own exception too.
        base_first = sorted(item.sources, key=lambda s: s.target != other.target)
        exception = await ControlledConsolidator("exception").compare(base_first, [])
        edited = await maintenance.edit(
            item.id,
            ConsolidationEdit(expected_version=edited.version, decision=exception),
            actor=None,
        )
        with pytest.raises(LearningConflict, match="active exception"):
            await maintenance.review(
                item.id,
                ReviewRequest(expected_version=edited.version, reason="Checked scope."),
                accept=True,
                actor=None,
            )

        # The original exception and the third rule cannot replace the general base together.
        original_exception = next(
            c
            for c in candidates
            if {r.learning_id for r in c.inputs}
            == {target.target.learning_id, third.id}
        )
        third_first = sorted(
            original_exception.sources, key=lambda s: s.target.learning_id != third.id
        )
        invalid = await ControlledConsolidator("supersede").compare(third_first, [])
        assert invalid.content
        invalid = invalid.model_copy(
            update={
                "content": invalid.content.model_copy(
                    update={"supersedes": (*invalid.content.supersedes, other.target)}
                )
            }
        )
        with pytest.raises(LearningError, match="relationship types"):
            await maintenance.edit(
                original_exception.id,
                ConsolidationEdit(expected_version=1, decision=invalid),
                actor=None,
            )
        # The untouched base can still receive another exception.
        sibling = await ControlledConsolidator("exception").compare(
            base_first[::-1], []
        )
        edited = await maintenance.edit(
            item.id,
            ConsolidationEdit(expected_version=edited.version, decision=sibling),
            actor=None,
        )
        await maintenance.review(
            item.id,
            ReviewRequest(expected_version=edited.version, reason="Second exception."),
            accept=True,
            actor=None,
        )
        assert len(await store.list_active()) == 3

    run(scenario())


def test_consolidation_failure_retry_and_no_change_audit(
    store: LearningStore, run
) -> None:
    async def scenario():
        await pair(store)
        model = ControlledConsolidator()
        model.fail = True
        maintenance = ConsolidationStore(store.database, model, store.embedder)
        identifier = (await maintenance.scan())[0]
        with pytest.raises(LearningError, match="analysis provider failed"):
            await maintenance.process(identifier)
        failed = await maintenance.inspect(identifier)
        assert failed.status == JobStatus.FAILED
        assert failed.error and "PRIVATE_PROVIDER_DETAIL" not in failed.error
        assert await maintenance.next_job() is None
        async with store.database.session() as session:
            await (
                await session.run(
                    "MATCH (c:Consolidation {id: $id}) SET c.updated_at = $old",
                    id=str(identifier),
                    old=datetime.now(UTC) - timedelta(seconds=31),
                )
            ).consume()
        assert await maintenance.next_job() == identifier
        model.fail = False
        await run_worker(maintenance, once=True)
        item = await maintenance.inspect(identifier)
        assert item.attempts == 2
        assert item.error is None
        assert item.decision is not None and item.decision.action == "keep"
        assert item.review_status is None
        assert await maintenance.scan() == []
        assert await maintenance.next_job() is None
        assert len(await store.list_active()) == 2

    run(scenario())


def test_worker_poll_fails_expired_final_attempts_in_both_queues(
    store: LearningStore,
    run,
) -> None:
    async def scenario():
        await pair(store)
        comparisons = ConsolidationStore(
            store.database, ControlledConsolidator(), store.embedder
        )
        pair_id = (await comparisons.scan())[0]
        proposals = ProposalStore(store.database, embedder=store.embedder)
        job = await proposals.enqueue(
            EvidenceInput(source_id="third-attempt", text="Retry."), actor=None
        )
        async with store.database.session() as session:
            await (
                await session.run(
                    "MATCH (j) WHERE j.id IN $ids SET j.status = 'processing', j.attempts = 3, "
                    "j.lease_until = $past, j.token = 'abandoned'",
                    ids=[str(job.id), str(pair_id)],
                    past=datetime.now(UTC) - timedelta(seconds=1),
                )
            ).consume()
        assert await proposals.next_job() is None
        assert await comparisons.next_job() is None
        for item in (await proposals.job(job.id), await comparisons.inspect(pair_id)):
            assert item.status == JobStatus.FAILED
            assert item.attempts == 3 and item.lease_until is None and item.error
        with pytest.raises(LearningConflict, match="exhausted"):
            await comparisons.process(pair_id, automatic=True)
        assert (await comparisons.process(pair_id)).status == JobStatus.COMPLETED

    run(scenario())


def test_decision_content_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="limitations"):
        ConsolidationDecision.model_validate(
            {
                "action": "supersede",
                "reason": "The newer decision replaces the older rule.",
                "target": {"learning_id": str(uuid4()), "revision": 1},
                "content": {"guidance": "Use jobs.", "limitations": "Misspelled."},
                "citations": [{"source_id": "review:1", "quote": "Use jobs."}],
            }
        )
