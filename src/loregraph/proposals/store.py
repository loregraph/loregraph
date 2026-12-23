"""Save evidence before extraction and require a review before activation."""

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from neo4j import AsyncManagedTransaction

from loregraph.actors import EXTRACTION_ACTOR, Actor, record_actor
from loregraph.db import Database
from loregraph.embeddings import Embedder, LocalEmbedder, embed_documents, search_text
from loregraph.errors import LearningConflict, LearningError, LearningNotFound
from loregraph.job_queue import (
    JobStatus,
    QueueLabel,
    call_provider,
    claim_job,
    complete_job,
    ensure_claimable,
    ensure_owner,
    lock_job,
    next_job,
    record_job_failure,
)
from loregraph.learnings.audience import AudienceFilter, require_owner
from loregraph.learnings.models import (
    Audience,
    Evidence,
    EvidenceInput,
    EvidenceReference,
    GuidanceContent,
    LearningStatus,
    RememberInput,
    ReviseInput,
)
from loregraph.learnings.scopes import EVIDENCE_PROJECTION, ModuleStore
from loregraph.learnings.transactions import (
    evidence_references,
    lock_link_targets,
    native_properties,
    read_evidence,
    read_learning,
    remember_learning,
    revise_learning,
    save_evidence,
    validate_citations,
)
from loregraph.model_runner import configured_runner
from loregraph.proposals.extraction import Extractor, ModelExtractor
from loregraph.proposals.models import (
    ExtractionJob,
    ExtractionResult,
    Proposal,
    ProposalAction,
    ProposalContent,
    ProposalEdit,
    SynthesisContext,
)
from loregraph.proposals.synthesis import synthesis_context
from loregraph.reviews import ReviewRequest, ReviewStatus

QUEUE: QueueLabel = "ExtractionJob"


async def _job(tx: AsyncManagedTransaction, job_id: str) -> ExtractionJob:
    result = await tx.run(
        "MATCH (j:ExtractionJob {id: $id})-[:EXTRACTS]->(e:Evidence) "
        "RETURN properties(j) AS job, " + EVIDENCE_PROJECTION + " AS evidence",
        id=job_id,
    )
    row = await result.single()
    if row is None:
        raise LearningNotFound(f"Extraction job {job_id} was not found.")
    return ExtractionJob.model_validate(
        {
            **native_properties(row["job"]),
            "evidence": native_properties(row["evidence"]),
        }
    )


async def _enqueue(
    tx: AsyncManagedTransaction,
    evidence: EvidenceInput,
    now: datetime,
    actor: Actor | None,
) -> ExtractionJob:
    actor_id = await record_actor(tx, actor)
    evidence_id = await save_evidence(tx, evidence, now, actor_id=actor_id)
    job_id = str(uuid5(NAMESPACE_URL, f"loregraph:extraction:{evidence.source_id}"))
    result = await tx.run(
        "MATCH (e:Evidence {id: $evidence_id}) "
        "MERGE (j:ExtractionJob {id: $id}) "
        "ON CREATE SET j.status = $status, j.attempts = 0, j.created_at = $now, "
        "j.updated_at = $now, j.submitted_by = $actor "
        "MERGE (j)-[:EXTRACTS]->(e)",
        evidence_id=evidence_id,
        id=job_id,
        status=JobStatus.PENDING.value,
        now=now,
        actor=actor_id,
    )
    await result.consume()
    return await _job(tx, job_id)


async def _claim(
    tx: AsyncManagedTransaction,
    job_id: str,
    token: str,
    now: datetime,
    automatic: bool = False,
) -> ExtractionJob:
    await lock_job(tx, QUEUE, job_id)
    job = await _job(tx, job_id)
    if job.status == JobStatus.COMPLETED:
        return job
    ensure_claimable(job, now, automatic=automatic)
    await claim_job(tx, QUEUE, job_id, token, now)
    return await _job(tx, job_id)


async def _supported(
    tx: AsyncManagedTransaction,
    content: ProposalContent,
    evidence: Evidence,
    submitted_by: UUID | None,
) -> RememberInput:
    if content.audience == Audience.PERSONAL and submitted_by is None:
        raise LearningError("Personal preferences require an identified submitter.")
    if content.quote not in evidence.text:
        raise LearningError(
            "A proposal's supporting quote must occur verbatim in its saved evidence."
        )
    request = await _remember_input(tx, content, evidence, submitted_by)
    await validate_citations(tx, evidence_references(request))
    return request


def _check_extracted_links(
    content: ProposalContent, target: GuidanceContent | None
) -> None:
    exceptions = target.exception_to if target else ()
    replacements = target.supersedes if target else ()
    if set(content.exception_to) != set(exceptions) or set(content.supersedes) != set(
        replacements
    ):
        raise LearningError(
            "Extraction must preserve relationship targets and types. Change links through proposal edit."
        )


async def _finish(
    tx: AsyncManagedTransaction,
    job_id: str,
    token: str,
    extracted: ExtractionResult,
    now: datetime,
    context: SynthesisContext | None = None,
) -> ExtractionJob:
    await ensure_owner(tx, QUEUE, job_id, token)
    job = await _job(tx, job_id)
    context = context or SynthesisContext()
    allowed_sources = {item.source_id for item in context.evidence} | {
        job.evidence.source_id
    }
    for item in context.learnings:
        allowed_sources.update(c.evidence.source_id for c in item.content.citations)
    targets = {item.target: item.content for item in context.learnings}
    worker_id = (
        await record_actor(tx, EXTRACTION_ACTOR) if extracted.proposals else None
    )
    for index, content in enumerate(extracted.proposals):
        if content.target is not None and content.target not in targets:
            raise LearningError(
                "Extraction proposed a target absent from its supplied context."
            )
        _check_extracted_links(
            content, targets[content.target] if content.target else None
        )
        if any(c.source_id not in allowed_sources for c in content.citations):
            raise LearningError(
                "Extraction cited evidence absent from its supplied context."
            )
        await _supported(tx, content, job.evidence, job.submitted_by)
        proposal_id = str(uuid5(UUID(job_id), str(index)))
        result = await tx.run(
            "MATCH (j:ExtractionJob {id: $job_id})-[:EXTRACTS]->(e:Evidence) "
            "CREATE (p:Proposal {id: $id, status: $status, version: 1, "
            "payload: $payload, original_payload: $payload, created_at: $now, updated_at: $now}) "
            "SET p.submitted_by = j.submitted_by, p.proposed_by = $worker, p.audience = $audience "
            "CREATE (j)-[:PROPOSED]->(p) CREATE (p)-[:DERIVED_FROM]->(e)",
            job_id=job_id,
            id=proposal_id,
            status=ReviewStatus.PENDING.value,
            payload=content.model_dump_json(),
            audience=content.audience.value,
            now=now,
            worker=worker_id,
        )
        await result.consume()
    await complete_job(tx, QUEUE, job_id, now, {"result_reason": extracted.reason})
    return await _job(tx, job_id)


async def _proposal(tx: AsyncManagedTransaction, proposal_id: str) -> Proposal:
    result = await tx.run(
        "MATCH (p:Proposal {id: $id})-[:DERIVED_FROM]->(e:Evidence) "
        "OPTIONAL MATCH (p)-[:ACCEPTED_AS]->(l:Learning) "
        "RETURN properties(p) AS proposal, l.id AS learning_id, "
        + EVIDENCE_PROJECTION
        + " AS evidence",
        id=proposal_id,
    )
    row = await result.single()
    if row is None:
        raise LearningNotFound(f"Proposal {proposal_id} was not found.")
    properties = native_properties(row["proposal"])
    proposal = Proposal.model_validate(
        {
            **properties,
            "content": ProposalContent.model_validate_json(properties["payload"]),
            "original_content": ProposalContent.model_validate_json(
                properties["original_payload"]
            ),
            "evidence": native_properties(row["evidence"]),
            "learning_id": row["learning_id"],
        }
    )
    references = {ref.source_id for ref in proposal.content.citations}
    if proposal.content.target is not None:
        target = proposal.content.target
        learning = await read_learning(tx, str(target.learning_id))
        proposal.target_content = learning.revisions[target.revision - 1]
        references.update(
            c.evidence.source_id for c in proposal.target_content.citations
        )
    proposal.related_evidence = [
        await read_evidence(tx, source_id)
        for source_id in sorted(references)
        if source_id != proposal.evidence.source_id
    ]
    return proposal


async def _lock_proposal(tx: AsyncManagedTransaction, proposal_id: str) -> Proposal:
    result = await tx.run(
        "MATCH (p:Proposal {id: $id}) SET p._lock = true REMOVE p._lock RETURN p.id",
        id=proposal_id,
    )
    if await result.single() is None:
        raise LearningNotFound(f"Proposal {proposal_id} was not found.")
    return await _proposal(tx, proposal_id)


async def _edit(
    tx: AsyncManagedTransaction,
    proposal_id: str,
    request: ProposalEdit,
    now: datetime,
    actor: Actor | None,
) -> Proposal:
    proposal = await _lock_proposal(tx, proposal_id)
    require_owner(proposal.content.audience, proposal.submitted_by, actor)
    require_owner(request.content.audience, proposal.submitted_by, actor)
    if proposal.status != ReviewStatus.PENDING:
        raise LearningConflict("Only pending proposals can be edited.")
    if (
        proposal.version == request.expected_version + 1
        and proposal.content == request.content
    ):
        return proposal
    if proposal.version != request.expected_version:
        raise LearningConflict("That proposal has changed. Inspect it again.")
    await _supported(tx, request.content, proposal.evidence, proposal.submitted_by)
    result = await tx.run(
        "MATCH (p:Proposal {id: $id}) SET p.payload = $payload, p.audience = $audience, "
        "p.version = p.version + 1, p.updated_at = $now, p.edited_by = $actor",
        id=proposal_id,
        payload=request.content.model_dump_json(),
        audience=request.content.audience.value,
        now=now,
        actor=await record_actor(tx, actor),
    )
    await result.consume()
    return await _proposal(tx, proposal_id)


async def _remember_input(
    tx: AsyncManagedTransaction,
    content: ProposalContent,
    evidence: Evidence,
    submitted_by: UUID | None,
) -> RememberInput:
    citations = {}
    if content.target is not None:
        learning = await read_learning(tx, str(content.target.learning_id))
        if learning.audience != content.audience or (
            learning.audience == Audience.PERSONAL
            and learning.created_by != submitted_by
        ):
            raise LearningConflict(
                "The proposal must match its target's audience and personal owner."
            )
        if (
            learning.current_revision != content.target.revision
            or learning.status != LearningStatus.ACTIVE
            or learning.superseded_by
        ):
            raise LearningConflict(
                "The proposal target changed. Inspect and update the proposal before accepting."
            )
        revision = learning.revisions[-1]
        if content.action == ProposalAction.REINFORCE and any(
            getattr(content, key) != getattr(revision, key)
            for key in GuidanceContent.model_fields
        ):
            raise LearningConflict(
                "Reinforcement must preserve the guidance and scope; use revise for a change."
            )
        citations = {
            c.evidence.source_id: EvidenceReference(
                source_id=c.evidence.source_id, quote=c.quote, stance=c.stance
            )
            for c in revision.citations
        }
    citations.pop(evidence.source_id, None)
    additions = {}
    for citation in content.citations:
        if citation.source_id == evidence.source_id:
            if citation.quote not in evidence.text:
                raise LearningError(
                    "A citation's quote must occur verbatim in its saved evidence."
                )
            if citation.stance != content.evidence_stance:
                raise LearningConflict(
                    "The primary source cannot both support and challenge a proposal."
                )
            # Models sometimes repeat the primary source with another valid quote.
            # The primary quote remains canonical; retain one citation per source.
            continue
        if (
            citation.source_id in additions
            and additions[citation.source_id] != citation
        ):
            raise LearningConflict(
                "One source cannot have conflicting citations in a proposal."
            )
        additions[citation.source_id] = citation
    citations.update(additions)
    return RememberInput(
        audience=content.audience,
        **content.model_dump(include=set(GuidanceContent.model_fields)),
        evidence=EvidenceInput(
            **evidence.model_dump(include=set(EvidenceInput.model_fields))
        ),
        quote=content.quote,
        evidence_stance=content.evidence_stance,
        citations=tuple(citations.values()),
    )


async def _review(
    tx: AsyncManagedTransaction,
    proposal_id: str,
    request: ReviewRequest,
    decision: ReviewStatus,
    embedding: list[float] | None,
    now: datetime,
    actor: Actor | None,
) -> Proposal:
    proposal = await _lock_proposal(tx, proposal_id)
    require_owner(proposal.content.audience, proposal.submitted_by, actor)
    if (
        proposal.status == decision
        and proposal.version == request.expected_version + 1
        and proposal.review_reason == request.reason
    ):
        return proposal
    if (
        proposal.status != ReviewStatus.PENDING
        or proposal.version != request.expected_version
    ):
        raise LearningConflict(
            "That proposal has changed or was already reviewed. Inspect it again."
        )
    if decision == ReviewStatus.ACCEPTED:
        if embedding is None:
            raise LearningError("Accepting a proposal requires an embedding.")
        # Pending proposals from older extractors also need explicit review of link changes.
        if proposal.version == 1:
            _check_extracted_links(proposal.content, proposal.target_content)
        if proposal.content.target:
            await lock_link_targets(
                tx,
                proposal.content.exception_to + proposal.content.supersedes,
                owner=str(proposal.content.target.learning_id),
            )
        submission = await _supported(
            tx, proposal.content, proposal.evidence, proposal.submitted_by
        )
        if proposal.content.target is None:
            learning = await remember_learning(
                tx,
                submission,
                now,
                embedding,
                actor=actor,
                created_by=proposal.submitted_by,
                learning_id=str(uuid5(UUID(proposal_id), "learning")),
            )
        else:
            target = proposal.content.target
            learning = await revise_learning(
                tx,
                str(target.learning_id),
                ReviseInput(
                    expected_revision=target.revision,
                    **submission.model_dump(exclude={"audience"}),
                ),
                now,
                embedding,
                actor=actor,
            )
        result = await tx.run(
            "MATCH (p:Proposal {id: $id}), (l:Learning {id: $learning_id}) "
            "CREATE (p)-[:ACCEPTED_AS]->(l)",
            id=proposal_id,
            learning_id=str(learning.id),
        )
        await result.consume()
    result = await tx.run(
        "MATCH (p:Proposal {id: $id}) SET p.status = $status, p.version = p.version + 1, "
        "p.review_reason = $reason, p.updated_at = $now, p.reviewed_by = $actor",
        id=proposal_id,
        status=decision.value,
        reason=request.reason,
        now=now,
        actor=await record_actor(tx, actor),
    )
    await result.consume()
    return await _proposal(tx, proposal_id)


async def _list_jobs(
    tx: AsyncManagedTransaction, status: JobStatus | None
) -> list[ExtractionJob]:
    result = await tx.run(
        "MATCH (j:ExtractionJob) WHERE $status IS NULL OR j.status = $status "
        "RETURN j.id AS id ORDER BY j.created_at, j.id",
        status=status.value if status else None,
    )
    return [await _job(tx, row["id"]) for row in await result.data()]


async def _list_proposals(
    tx: AsyncManagedTransaction,
    status: ReviewStatus | None,
    job_id: UUID | None,
    audience: AudienceFilter | None,
) -> list[Proposal]:
    result = await tx.run(
        "MATCH (j:ExtractionJob)-[:PROPOSED]->(p:Proposal) "
        "WHERE ($status IS NULL OR p.status = $status) "
        "AND ($job_id IS NULL OR j.id = $job_id) "
        "AND ($all OR ($shared AND coalesce(p.audience, 'shared') = 'shared') "
        "OR (p.audience = 'personal' AND p.submitted_by = $personal_creator)) "
        "RETURN p.id AS id ORDER BY p.created_at, p.id",
        status=status.value if status else None,
        job_id=str(job_id) if job_id else None,
        all=audience is None,
        parameters=(audience or AudienceFilter()).parameters(),
    )
    return [await _proposal(tx, row["id"]) for row in await result.data()]


class ProposalStore:
    def __init__(
        self,
        database: Database,
        extractor: Extractor | None = None,
        embedder: Embedder | None = None,
    ) -> None:
        self.database = database
        self.extractor = extractor or ModelExtractor(
            configured_runner(database.settings)
        )
        self.embedder = embedder or LocalEmbedder(database.settings.embedding_cache)

    async def enqueue(
        self, evidence: EvidenceInput, *, actor: Actor | None
    ) -> ExtractionJob:
        async with self.database.session() as session:
            return await session.execute_write(
                _enqueue, evidence, datetime.now(UTC), actor
            )

    async def job(self, job_id: UUID) -> ExtractionJob:
        async with self.database.session() as session:
            return await session.execute_read(_job, str(job_id))

    async def jobs(self, status: JobStatus | None = None) -> list[ExtractionJob]:
        async with self.database.session() as session:
            return await session.execute_read(_list_jobs, status)

    async def next_job(self) -> UUID | None:
        return await next_job(self.database, QUEUE)

    async def process(self, job_id: UUID, *, automatic: bool = False) -> ExtractionJob:
        token = str(uuid4())
        async with self.database.session() as session:
            job = await session.execute_write(
                _claim, str(job_id), token, datetime.now(UTC), automatic
            )
        if job.status == JobStatus.COMPLETED:
            return job
        async with record_job_failure(self.database, QUEUE, job_id, token):
            modules = await ModuleStore(self.database).list()
            context = await synthesis_context(
                self.database,
                self.embedder,
                job.evidence,
                submitted_by=job.submitted_by,
            )
            extracted = await call_provider(
                self.extractor.extract(job.evidence, modules, context)
            )
            async with self.database.session() as session:
                return await session.execute_write(
                    _finish, str(job_id), token, extracted, datetime.now(UTC), context
                )

    async def inspect(self, proposal_id: UUID) -> Proposal:
        async with self.database.session() as session:
            return await session.execute_read(_proposal, str(proposal_id))

    async def list(
        self,
        status: ReviewStatus | None = ReviewStatus.PENDING,
        job_id: UUID | None = None,
        *,
        audience: AudienceFilter | None = None,
    ) -> list[Proposal]:
        async with self.database.session() as session:
            return await session.execute_read(_list_proposals, status, job_id, audience)

    async def edit(
        self, proposal_id: UUID, request: ProposalEdit, *, actor: Actor | None
    ) -> Proposal:
        async with self.database.session() as session:
            return await session.execute_write(
                _edit, str(proposal_id), request, datetime.now(UTC), actor
            )

    async def accept(
        self, proposal_id: UUID, request: ReviewRequest, *, actor: Actor | None
    ) -> Proposal:
        proposal = await self.inspect(proposal_id)
        require_owner(proposal.content.audience, proposal.submitted_by, actor)
        if (
            proposal.status == ReviewStatus.PENDING
            and proposal.version != request.expected_version
        ):
            raise LearningConflict("That proposal has changed. Inspect it again.")
        embedding = (
            await embed_documents(
                self.embedder,
                [
                    search_text(
                        proposal.content.guidance,
                        proposal.content.rationale,
                        proposal.content.applicability,
                        proposal.content.limitation,
                    )
                ],
            )
        )[0]
        async with self.database.session() as session:
            return await session.execute_write(
                _review,
                str(proposal_id),
                request,
                ReviewStatus.ACCEPTED,
                embedding,
                datetime.now(UTC),
                actor,
            )

    async def dismiss(
        self, proposal_id: UUID, request: ReviewRequest, *, actor: Actor | None
    ) -> Proposal:
        async with self.database.session() as session:
            return await session.execute_write(
                _review,
                str(proposal_id),
                request,
                ReviewStatus.DISMISSED,
                None,
                datetime.now(UTC),
                actor,
            )
