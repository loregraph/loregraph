from uuid import uuid4

import pytest
from test_consolidation import ControlledConsolidator
from test_proposals import ControlledExtractor

from loregraph.actors import (
    CONSOLIDATION_ACTOR,
    EXTRACTION_ACTOR,
    Actor,
    ActorKind,
    list_actors,
)
from loregraph.consolidation.store import ConsolidationStore
from loregraph.errors import LearningConflict
from loregraph.learnings.models import EvidenceInput, RememberInput, ReviseInput
from loregraph.learnings.store import LearningStore
from loregraph.proposals.models import ExtractionResult, ProposalContent
from loregraph.proposals.store import ProposalStore
from loregraph.reviews import ReviewRequest


def test_explicit_creators_survive_retries_and_merges(
    store: LearningStore, run
) -> None:
    async def scenario() -> None:
        ana = Actor(id=uuid4(), kind=ActorKind.LOCAL, name="Ana")
        ben = Actor(id=uuid4(), kind=ActorKind.LOCAL, name="Ben")
        feedback = "Keep transactions short for shared rows."
        input_a = RememberInput(
            guidance=feedback,
            evidence=EvidenceInput(source_id="ana:1", text=feedback),
        )
        first = await store.remember(input_a, actor=ana)
        assert await store.remember(input_a, actor=ben) == first
        renamed = ana.model_copy(update={"name": "Ana M."})
        second = await store.remember(
            input_a.model_copy(
                update={"evidence": EvidenceInput(source_id="ana:2", text=feedback)}
            ),
            actor=renamed,
        )

        comparisons = ConsolidationStore(
            store.database, ControlledConsolidator("merge"), store.embedder
        )
        comparison = await comparisons.process((await comparisons.scan())[0])
        assert comparison.proposed_by == CONSOLIDATION_ACTOR.id
        review = ReviewRequest(expected_version=comparison.version, reason="Same rule.")
        merged = await comparisons.review(comparison.id, review, accept=True, actor=ben)
        assert merged.reviewed_by == ben.id
        assert (
            await comparisons.review(comparison.id, review, accept=True, actor=ana)
            == merged
        )
        assert merged.decision and merged.decision.target
        target = await store.inspect(merged.decision.target.learning_id)
        assert target.created_by == ana.id
        assert [r.created_by for r in target.revisions] == [ana.id, ben.id]
        assert {
            citation.evidence.submitted_by
            for citation in target.revisions[-1].citations
        } == {ana.id}
        for original in (first, second):
            assert (await store.inspect(original.id)).created_by == ana.id

        with pytest.raises(LearningConflict, match="different kind"):
            await store.remember(
                input_a.model_copy(
                    update={"evidence": EvidenceInput(source_id="new", text=feedback)}
                ),
                actor=Actor(id=ana.id, kind=ActorKind.SERVICE, name="Conflict"),
            )
        async with store.database.session() as session:
            actors = {a.id: a for a in await session.execute_read(list_actors)}
        assert actors == {a.id: a for a in (renamed, ben, CONSOLIDATION_ACTOR)}

    run(scenario())


@pytest.mark.parametrize("with_submitter", [True, False])
def test_proposal_approval_keeps_submitter_and_reviewer_distinct(
    store: LearningStore, run, with_submitter: bool
) -> None:
    async def scenario() -> None:
        ana = Actor(id=uuid4(), kind=ActorKind.LOCAL, name="Ana")
        ben = Actor(id=uuid4(), kind=ActorKind.LOCAL, name="Ben")
        creator = ana if with_submitter else None
        creator_id = ana.id if with_submitter else None
        evidence = EvidenceInput(
            source_id="pr:42:comment:7", text="Sam: Prefer named queue stages."
        )
        extractor = ControlledExtractor(
            ExtractionResult(
                proposals=[
                    ProposalContent(
                        guidance="Use named queue stages.", quote=evidence.text
                    )
                ]
            )
        )
        proposals = ProposalStore(store.database, extractor, store.embedder)
        job = await proposals.enqueue(evidence, actor=creator)
        assert await proposals.enqueue(evidence, actor=ben) == job
        assert job.submitted_by == job.evidence.submitted_by == creator_id
        await proposals.process(job.id)
        proposal = (await proposals.list(job_id=job.id))[0]
        assert proposal.submitted_by == creator_id
        assert proposal.proposed_by == EXTRACTION_ACTOR.id

        review = ReviewRequest(
            expected_version=proposal.version, reason="Fits other workers."
        )
        accepted = await proposals.accept(proposal.id, review, actor=ben)
        assert accepted.reviewed_by == ben.id
        assert await proposals.accept(proposal.id, review, actor=ana) == accepted
        with pytest.raises(LearningConflict):
            await proposals.dismiss(proposal.id, review, actor=ana)

        assert accepted.learning_id is not None
        learning = await store.inspect(accepted.learning_id)
        first = learning.revisions[0]
        assert learning.created_by == creator_id
        assert first.created_by == ben.id
        assert first.evidence.text == evidence.text
        assert first.evidence.submitted_by == creator_id

        revised = await store.revise(
            learning.id,
            ReviseInput(
                expected_revision=1,
                guidance="Name each queue stage for debugging.",
                evidence=EvidenceInput(
                    source_id="updated-rule", text="Name each queue stage."
                ),
            ),
            actor=ana,
        )
        assert revised.created_by == creator_id
        assert [revision.created_by for revision in revised.revisions] == [
            ben.id,
            ana.id,
        ]

    run(scenario())
