import pytest
from fastmcp import Client

from loregraph.errors import LearningConflict, LearningError
from loregraph.job_queue import JobStatus
from loregraph.learnings.models import (
    EvidenceInput,
    EvidenceReference,
    EvidenceStance,
    LearningRef,
    LearningScope,
    ModuleInput,
    RecallInput,
    RememberInput,
)
from loregraph.learnings.store import LearningStore
from loregraph.model_runner import strict_schema
from loregraph.proposals.models import (
    ExtractionResult,
    ProposalContent,
    ProposalEdit,
    SynthesisContext,
)
from loregraph.proposals.store import ProposalStore
from loregraph.reviews import ReviewRequest, ReviewStatus
from loregraph.server import create_server


def test_strict_schema_preserves_descriptions_on_referenced_fields() -> None:
    schema = strict_schema(ExtractionResult)
    stance = schema["$defs"]["EvidenceReference"]["properties"]["stance"]
    assert stance["description"]
    assert stance["anyOf"] == [{"$ref": "#/$defs/EvidenceStance"}]
    assert "$ref" not in stance


class ControlledExtractor:
    def __init__(self, result: ExtractionResult | Exception) -> None:
        self.result = result
        self.calls = 0

    async def extract(
        self,
        evidence: EvidenceInput,
        modules: list[ModuleInput],
        context: SynthesisContext,
    ) -> ExtractionResult:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.mark.parametrize("accept", [True, False])
def test_mcp_proposal_review(store: LearningStore, run, accept: bool) -> None:
    async def scenario() -> None:
        evidence = EvidenceInput(source_id="review", text="Queue database work.")
        content = ProposalContent(guidance=evidence.text, quote=evidence.text)
        worker = ProposalStore(
            store.database,
            ControlledExtractor(ExtractionResult(proposals=[content])),
            store.embedder,
        )
        async with Client(create_server(store)) as client:
            job = await client.call_tool(
                "propose", {"evidence": evidence.model_dump(mode="json")}
            )
            key = {"job_id": str(job.data.id)}
            jobs = await client.call_tool("job_list", {})
            assert jobs.data[0].id == job.data.id
            inspected = await client.call_tool("job_inspect", key)
            assert inspected.data.id == job.data.id
            await worker.process(job.data.id)
            pending = await client.call_tool("proposal_list", key)
            proposal = {"proposal_id": str(pending.data[0].id)}
            inspected = await client.call_tool("proposal_inspect", proposal)
            edited = await client.call_tool(
                "proposal_edit",
                {
                    **proposal,
                    "request": {
                        "expected_version": inspected.data.version,
                        "content": {
                            **content.model_dump(mode="json"),
                            "guidance": "Use a job queue.",
                        },
                    },
                },
            )
            args = {
                **proposal,
                "request": {
                    "expected_version": edited.data.version,
                    "reason": "Reviewed evidence.",
                },
            }
            if accept:
                result = await client.call_tool("proposal_accept", args)
                assert result.data.status == "accepted"
            else:
                result = await client.call_tool("proposal_dismiss", args)
                assert result.data.status == "dismissed"
            assert bool((await client.call_tool("learning_list", {})).data) is accept

    run(scenario())


def test_repeated_primary_citation_counts_once_and_rejects_conflicts(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        evidence = EvidenceInput(
            source_id="primary-quote",
            text="Match complexity to requirements. Avoid speculative machinery.",
        )
        content = ProposalContent(
            guidance="Match complexity to requirements.",
            quote=evidence.text,
            citations=(
                EvidenceReference(
                    source_id=evidence.source_id, quote="Avoid speculative machinery."
                ),
            ),
        )
        proposals = ProposalStore(
            store.database,
            ControlledExtractor(ExtractionResult(proposals=[content])),
            store.embedder,
        )
        job = await proposals.enqueue(evidence, actor=None)
        await proposals.process(job.id)
        proposal = (await proposals.list(job_id=job.id))[0]
        for citation, error in (
            (
                EvidenceReference(
                    source_id=evidence.source_id, quote="Not in the source"
                ),
                LearningError,
            ),
            (
                EvidenceReference(
                    source_id=evidence.source_id,
                    quote=evidence.text,
                    stance=EvidenceStance.CHALLENGES,
                ),
                LearningConflict,
            ),
        ):
            with pytest.raises(error):
                await proposals.edit(
                    proposal.id,
                    ProposalEdit(
                        expected_version=1,
                        content=content.model_copy(update={"citations": (citation,)}),
                    ),
                    actor=None,
                )
        accepted = await proposals.accept(
            proposal.id,
            ReviewRequest(
                expected_version=1, reason="One source with two valid quoted passages."
            ),
            actor=None,
        )
        assert accepted.learning_id is not None
        saved = (await store.inspect(accepted.learning_id)).revisions[0]
        assert len(saved.citations) == 1
        assert saved.citations[0].quote == evidence.text
        assert accepted.original_content == content

    run(scenario())


def test_review_controls_activation_and_retries_preserve_identity(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        evidence = EvidenceInput(
            source_id="conversation:review:1",
            text="Keep standard timestamps. Use jobs for database work. Keep the old widget.",
            files=("app/model.rb",),
        )
        contents = [
            ProposalContent(guidance=quote, quote=quote)
            for quote in evidence.text.split(". ")
        ]
        extractor = ControlledExtractor(ExtractionResult(proposals=contents))
        proposals = ProposalStore(store.database, extractor, store.embedder)
        job = await proposals.enqueue(evidence, actor=None)
        await proposals.process(job.id)
        assert await store.list_active() == []
        pending = await proposals.list(job_id=job.id)
        assert len(pending) == 3
        by_guidance = {p.content.guidance: p for p in pending}
        timestamp = by_guidance["Keep standard timestamps"]
        edited = await proposals.edit(
            timestamp.id,
            ProposalEdit(
                expected_version=1,
                content=timestamp.content.model_copy(
                    update={"scope": LearningScope(files=("app/model.rb",))}
                ),
            ),
            actor=None,
        )
        assert edited.original_content.scope.repository_wide
        with pytest.raises(LearningConflict):
            await proposals.accept(
                edited.id,
                ReviewRequest(expected_version=1, reason="Stale review"),
                actor=None,
            )
        review = ReviewRequest(
            expected_version=2, reason="Matches the correction and narrowed file scope."
        )
        accepted = await proposals.accept(edited.id, review, actor=None)
        assert accepted == await proposals.accept(edited.id, review, actor=None)
        assert accepted.learning_id is not None
        learning = await store.inspect(accepted.learning_id)
        assert learning.revisions[0].evidence == edited.evidence
        assert (
            await store.recall(RecallInput(files=("other/file.rb",)))
        ).learnings == []

        # Distinct proposals can share the same preserved source evidence.
        jobs = by_guidance["Use jobs for database work"]
        second = await proposals.accept(
            jobs.id,
            ReviewRequest(expected_version=1, reason="Explicit correction."),
            actor=None,
        )
        assert second.learning_id != accepted.learning_id
        unwanted = by_guidance["Keep the old widget."]
        dismissed = await proposals.dismiss(
            unwanted.id,
            ReviewRequest(expected_version=1, reason="Obsolete context."),
            actor=None,
        )
        assert dismissed.status == ReviewStatus.DISMISSED
        assert len(await store.list_active()) == 2
        assert await proposals.list() == []
        assert (await proposals.enqueue(evidence, actor=None)).id == job.id
        await proposals.process(job.id)
        assert extractor.calls == 1
        assert len(await proposals.list(status=None)) == 3
        with pytest.raises(LearningConflict):
            await proposals.enqueue(
                evidence.model_copy(update={"text": "Changed original text"}),
                actor=None,
            )

    run(scenario())


def test_extraction_failure_keeps_evidence_and_rejects_invented_quotes(
    store: LearningStore,
    run,
) -> None:
    async def scenario() -> None:
        evidence = EvidenceInput(
            source_id="conversation:failure:1",
            text="Original correction, including  spacing.\n",
        )
        extractor = ControlledExtractor(RuntimeError("PRIVATE_PROVIDER_DETAIL"))
        proposals = ProposalStore(store.database, extractor, store.embedder)
        job = await proposals.enqueue(evidence, actor=None)
        with pytest.raises(LearningError, match="analysis provider failed"):
            await proposals.process(job.id)
        failed = await proposals.job(job.id)
        assert failed.status == JobStatus.FAILED
        assert failed.evidence.text == evidence.text
        assert failed.error and "PRIVATE_PROVIDER_DETAIL" not in failed.error
        assert await proposals.list() == []
        extractor.result = ExtractionResult(
            proposals=[
                ProposalContent(
                    guidance="First candidate", quote="Original correction"
                ),
                ProposalContent(
                    guidance="Unsupported candidate", quote="Invented quote"
                ),
            ]
        )
        with pytest.raises(LearningError, match="verbatim"):
            await proposals.process(job.id)
        assert await proposals.list() == []  # Roll back the whole extraction result.
        assert await store.list_active() == []
        with pytest.raises(ValueError, match="must explain why"):
            ExtractionResult(proposals=[])
        reason = "The excerpt contains no reusable decision or correction."
        extractor.result = ExtractionResult(proposals=[], reason=reason)
        completed = await proposals.process(job.id)
        assert completed.status == JobStatus.COMPLETED
        assert completed.error is None
        assert completed.attempts == 3
        assert completed.evidence.text == evidence.text
        assert (await proposals.job(job.id)).result_reason == reason
        assert await proposals.list(job_id=job.id) == []
        assert await store.list_active() == []
        assert (await proposals.process(job.id)).result_reason == reason
        assert extractor.calls == 3

    run(scenario())


def test_only_reviewers_can_change_proposal_links(store: LearningStore, run) -> None:
    async def scenario() -> None:
        base = await store.remember(
            RememberInput(
                guidance="Use jobs.",
                evidence=EvidenceInput(source_id="base", text="Use jobs."),
            ),
            actor=None,
        )
        ref = LearningRef(learning_id=base.id, revision=1)
        evidence = EvidenceInput(source_id="replacement", text="Run inline.")
        clean = ProposalContent(guidance=evidence.text, quote=evidence.text)
        linked = clean.model_copy(update={"supersedes": (ref,)})
        extractor = ControlledExtractor(ExtractionResult(proposals=[clean, linked]))
        proposals = ProposalStore(store.database, extractor, store.embedder)
        job = await proposals.enqueue(evidence, actor=None)
        with pytest.raises(LearningError, match="relationship"):
            await proposals.process(job.id)
        assert await proposals.list() == []
        extractor.result = ExtractionResult(proposals=[clean])
        await proposals.process(job.id)
        pending = (await proposals.list())[0]
        # A pre-fix proposal can already contain this link when the worker starts.
        async with store.database.session() as session:
            await (
                await session.run(
                    "MATCH (p:Proposal {id: $id}) SET p.payload = $old, p.original_payload = $old",
                    id=str(pending.id),
                    old=linked.model_dump_json(),
                )
            ).consume()
        with pytest.raises(LearningError, match="relationship"):
            await proposals.accept(
                pending.id,
                ReviewRequest(expected_version=1, reason="Accept guidance."),
                actor=None,
            )
        edited = await proposals.edit(
            pending.id, ProposalEdit(expected_version=1, content=linked), actor=None
        )
        await proposals.accept(
            pending.id,
            ReviewRequest(
                expected_version=edited.version, reason="Verified replacement."
            ),
            actor=None,
        )
        (replacement,) = (await store.inspect(base.id)).superseded_by
        revision = ProposalContent(
            action="revise",
            target=replacement,
            guidance="Run reviewed jobs inline.",
            quote="Reviewed jobs.",
        )
        follow_up = await proposals.enqueue(
            EvidenceInput(source_id="revision", text=revision.quote), actor=None
        )
        extractor.result = ExtractionResult(proposals=[revision])
        with pytest.raises(LearningError, match="relationship"):
            await proposals.process(follow_up.id)
        extractor.result = ExtractionResult(
            proposals=[revision.model_copy(update={"supersedes": (ref,)})]
        )
        assert (await proposals.process(follow_up.id)).status == JobStatus.COMPLETED

    run(scenario())
