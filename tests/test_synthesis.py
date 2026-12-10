import pytest
from test_proposals import ControlledExtractor

from loregraph.errors import LearningConflict, LearningError
from loregraph.learnings.models import (
    Derivation,
    EvidenceInput,
    EvidenceReference,
    EvidenceStance,
    GuidanceContent,
    LearningRef,
    LearningScope,
    RecallInput,
    RememberInput,
    ReviseInput,
)
from loregraph.learnings.store import LearningStore
from loregraph.proposals.models import (
    ExtractionResult,
    ProposalAction,
    ProposalContent,
    ProposalEdit,
)
from loregraph.proposals.store import ProposalStore
from loregraph.proposals.synthesis import synthesis_context
from loregraph.reviews import ReviewRequest


def test_multiple_sources_preserve_history_and_legacy_records(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        original = await store.remember(
            RememberInput(
                guidance="Keep standard timestamps.",
                evidence=EvidenceInput(
                    source_id="first", text="Keep standard timestamps."
                ),
            ),
            actor=None,
        )
        # An actual phase-7-shaped record has no quote, primary marker or derivation.
        async with store.database.session() as session:
            result = await session.run(
                "MATCH (e:Evidence)-[s:SUPPORTS]->(r:LearningRevision) "
                "REMOVE s.quote, r.primary_evidence_id, r.derivation, r.rationale_derivation, e.context_json"
            )
            await result.consume()
        legacy = await store.inspect(original.id)
        assert legacy == original
        revision = ReviseInput(
            expected_revision=1,
            guidance=original.revisions[0].guidance,
            evidence=EvidenceInput(
                source_id="second", text="Keep them for audit records too."
            ),
            citations=(
                EvidenceReference(source_id="first", quote="Keep standard timestamps."),
            ),
        )
        updated = await store.revise(original.id, revision, actor=None)
        assert len(updated.revisions) == 2
        assert updated.revisions[0] == original.revisions[0]
        assert len(updated.revisions[1].citations) == 2
        assert await store.revise(original.id, revision, actor=None) == updated
        # A fresh expected_revision must not turn the same snapshot into new history.
        unchanged = revision.model_copy(update={"expected_revision": 2})
        assert await store.revise(original.id, unchanged, actor=None) == updated
        # Choosing a different primary source within the same set is not new evidence.
        primary_swapped = ReviseInput(
            expected_revision=2,
            guidance=revision.guidance,
            evidence=original.revisions[0].evidence,
            citations=(
                EvidenceReference(source_id="second", quote=revision.evidence.text),
            ),
        )
        assert await store.revise(original.id, primary_swapped, actor=None) == updated
        recalled = await store.recall(RecallInput(files=("new/file.rb",)))
        assert len(recalled.learnings) == 1
        assert recalled.learnings[0].supporting_sources == 2
        with pytest.raises(LearningConflict):
            await store.revise(
                original.id,
                revision.model_copy(update={"guidance": "Stale change"}),
                actor=None,
            )
        invalid = revision.model_copy(
            update={
                "expected_revision": 2,
                "citations": (EvidenceReference(source_id="first", quote="invented"),),
            }
        )
        with pytest.raises(LearningError, match="verbatim"):
            await store.revise(original.id, invalid, actor=None)
        assert await store.inspect(original.id) == updated

    run(scenario())


def test_synthesis_reinforces_then_revises_with_counterevidence(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        original = await store.remember(
            RememberInput(
                guidance="Start with prompting when occasional noncompliance is acceptable.",
                applicability="The feature explicitly tolerates occasional noncompliance.",
                limitation="Strict guarantees may need runtime enforcement.",
                derivation=Derivation.INFERRED,
                evidence=EvidenceInput(
                    source_id="prompt:first",
                    text="These hooks are overkill for the lite feature.",
                ),
                scope=LearningScope(files=("features/first.py",)),
            ),
            actor=None,
        )
        evidence = EvidenceInput(
            source_id="prompt:second",
            text="Prompt changes suffice when occasional noncompliance is acceptable.",
            files=("another/module.py",),
        )
        content = ProposalContent(
            **original.revisions[0].model_dump(
                include=set(GuidanceContent.model_fields)
            ),
            quote=evidence.text,
            action=ProposalAction.REINFORCE,
            target=LearningRef(learning_id=original.id, revision=1),
        )
        extractor = ControlledExtractor(ExtractionResult(proposals=[content]))
        proposals = ProposalStore(store.database, extractor, store.embedder)
        job = await proposals.enqueue(evidence, actor=None)
        context = await synthesis_context(store.database, store.embedder, job.evidence)
        assert (
            context.learnings[0].target.learning_id == original.id
        )  # Across hard scopes.
        await proposals.process(job.id)
        pending = (await proposals.list(job_id=job.id))[0]
        assert pending.target_content == original.revisions[0]
        assert pending.related_evidence[0].source_id == "prompt:first"
        with pytest.raises(LearningConflict, match="Reinforcement"):
            await proposals.edit(
                pending.id,
                ProposalEdit(
                    expected_version=1,
                    content=content.model_copy(update={"guidance": "Different rule"}),
                ),
                actor=None,
            )
        stale_job = await proposals.enqueue(
            EvidenceInput(source_id="stale", text=evidence.text), actor=None
        )
        await proposals.process(stale_job.id)
        stale_proposal = (await proposals.list(job_id=stale_job.id))[0]
        review = ReviewRequest(
            expected_version=1, reason="Same decision, another example."
        )
        accepted = await proposals.accept(pending.id, review, actor=None)
        assert accepted == await proposals.accept(pending.id, review, actor=None)
        assert accepted.learning_id == original.id
        assert len(await store.list_active()) == 1
        updated = await store.inspect(original.id)
        assert len(updated.revisions[-1].citations) == 2

        # Another pending proposal against the old revision must not overwrite it.
        with pytest.raises(LearningConflict, match="target changed"):
            await proposals.accept(stale_proposal.id, review, actor=None)

        exception = EvidenceInput(
            source_id="prompt:exception",
            text="This path needs a strict guarantee, so enforce it at runtime.",
        )
        extractor.result = ExtractionResult(
            proposals=[
                content.model_copy(
                    update={
                        "action": ProposalAction.REVISE,
                        "target": LearningRef(learning_id=original.id, revision=2),
                        "scope": LearningScope(),
                        "quote": exception.text,
                        "evidence_stance": EvidenceStance.CHALLENGES,
                    }
                )
            ]
        )
        job = await proposals.enqueue(exception, actor=None)
        await proposals.process(job.id)
        pending = (await proposals.list(job_id=job.id))[0]
        await proposals.accept(
            pending.id,
            ReviewRequest(
                expected_version=1,
                reason="Preserve the counterexample and review broader applicability.",
            ),
            actor=None,
        )
        final = await store.inspect(original.id)
        assert final.current_revision == 3
        assert len(final.revisions[-1].citations) == 3
        assert final.revisions[0].scope.files == ("features/first.py",)
        recalled = await store.recall(RecallInput(files=("new/module.py",)))
        assert len(recalled.learnings) == 1
        assert recalled.learnings[0].supporting_sources == 2
        assert recalled.learnings[0].challenging_sources == 1
        assert recalled.learnings[0].applicability == content.applicability

    run(scenario())
