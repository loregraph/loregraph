"""Transaction functions that read and write learnings, shared by every store."""

import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from neo4j import AsyncManagedTransaction
from neo4j.time import DateTime

from loregraph.actors import Actor, record_actor
from loregraph.embeddings import MODEL, search_text
from loregraph.errors import LearningConflict, LearningError, LearningNotFound
from loregraph.learnings.annotations import (
    attach_annotations,
    refresh_target_annotations,
)
from loregraph.learnings.audience import AudienceFilter, require_owner
from loregraph.learnings.models import (
    ActiveLearning,
    Evidence,
    EvidenceInput,
    EvidenceReference,
    EvidenceStance,
    GuidanceContent,
    Learning,
    LearningRef,
    LearningRevision,
    LearningStatus,
    LearningSubmission,
    RememberInput,
    RetireInput,
    ReviseInput,
    Topic,
    TopicAssignment,
)
from loregraph.learnings.scopes import (
    EVIDENCE_PROJECTION,
    REVISION_PROJECTION,
    active_learning,
    active_rows,
    attach_context,
)
from loregraph.learnings.search import mark_current_searchable
from loregraph.learnings.topics import TOPIC_PROJECTION, require_topics, update_topics


def evidence_node_id(source_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"loregraph:evidence:{source_id}"))


def native_properties(properties: Mapping[str, Any]) -> dict[str, Any]:
    result = {
        key: value.to_native() if isinstance(value, DateTime) else value
        for key, value in properties.items()
    }
    if "context_json" in result:
        result["context"] = json.loads(result.pop("context_json"))
    return result


async def read_evidence(tx: AsyncManagedTransaction, source_id: str) -> Evidence:
    result = await tx.run(
        "MATCH (e:Evidence {id: $id}) RETURN " + EVIDENCE_PROJECTION + " AS evidence",
        id=evidence_node_id(source_id),
    )
    row = await result.single()
    if row is None:
        raise LearningNotFound(f"Evidence {source_id} was not found.")
    return Evidence.model_validate(native_properties(row["evidence"]))


def evidence_references(request: LearningSubmission) -> tuple[EvidenceReference, ...]:
    primary = EvidenceReference(
        source_id=request.evidence.source_id,
        quote=request.quote or request.evidence.text,
        stance=request.evidence_stance,
    )
    refs = {primary.source_id: primary}
    for ref in request.citations:
        if ref.source_id in refs and ref != refs[ref.source_id]:
            raise LearningConflict(
                "One source cannot have conflicting citations in a revision."
            )
        refs[ref.source_id] = ref
    return tuple(refs[key] for key in sorted(refs))


async def validate_citations(
    tx: AsyncManagedTransaction, refs: tuple[EvidenceReference, ...]
) -> None:
    for ref in refs:
        item = await read_evidence(tx, ref.source_id)
        if ref.quote not in item.text:
            raise LearningError(
                "A supporting quote must occur verbatim in its saved evidence."
            )
    if not any(ref.stance == EvidenceStance.SUPPORTS for ref in refs):
        raise LearningError("A learning must have at least one supporting source.")


async def read_learning(tx: AsyncManagedTransaction, learning_id: str) -> Learning:
    result = await tx.run(
        "MATCH (l:Learning {id: $id})-[:HAS_REVISION]->(r:LearningRevision) "
        "MATCH (e:Evidence)-[link:SUPPORTS|CHALLENGES]->(r) "
        "WITH l, r, e, link ORDER BY e.source_id "
        "WITH l, r, collect({evidence: " + EVIDENCE_PROJECTION + ", "
        "quote: coalesce(link.quote, e.text), stance: toLower(type(link))}) AS citations "
        "WITH l, r, citations ORDER BY r.number "
        "RETURN properties(l) AS learning, "
        "collect({revision: "
        + REVISION_PROJECTION
        + ", citations: citations}) AS history, "
        "[(l)-[:HAS_REVISION]->(current:LearningRevision)<-[:SUPERSEDES]-(replacement:LearningRevision)"
        "<-[:HAS_REVISION]-(owner:Learning) WHERE current.number = l.current_revision "
        "| {learning_id: owner.id, revision: replacement.number}] AS superseded_by, "
        + TOPIC_PROJECTION
        + " AS topics",
        id=learning_id,
    )
    row = await result.single()
    if row is None:
        raise LearningNotFound(f"Learning {learning_id} was not found.")
    return Learning.model_validate(
        {
            **native_properties(row["learning"]),
            "superseded_by": row["superseded_by"],
            "topics": row["topics"],
            "revisions": [
                {
                    **native_properties(item["revision"]),
                    "evidence": native_properties(
                        next(
                            (
                                c["evidence"]
                                for c in item["citations"]
                                if c["evidence"]["id"]
                                == item["revision"].get("primary_evidence_id")
                            ),
                            item["citations"][0]["evidence"],
                        )
                    ),
                    "citations": [
                        {**c, "evidence": native_properties(c["evidence"])}
                        for c in item["citations"]
                    ],
                }
                for item in row["history"]
            ],
        }
    )


async def lock_learning(tx: AsyncManagedTransaction, learning_id: str) -> None:
    # Neo4j holds the write lock until commit, even after this property is removed.
    # Acquire it before reading the version so concurrent edits cannot both win.
    result = await tx.run(
        "MATCH (l:Learning {id: $id}) "
        "SET l._write_lock = true REMOVE l._write_lock RETURN l.id",
        id=learning_id,
    )
    if await result.single() is None:
        raise LearningNotFound(f"Learning {learning_id} was not found.")


async def assign_topics(
    tx: AsyncManagedTransaction,
    learning_id: str,
    request: TopicAssignment,
    actor: Actor | None,
) -> list[Topic]:
    await lock_learning(tx, learning_id)
    return await update_topics(tx, learning_id, request, actor=actor)


async def lock_link_targets(
    tx: AsyncManagedTransaction,
    refs: tuple[LearningRef, ...],
    *,
    owner: str | None = None,
) -> None:
    ids = {str(ref.learning_id) for ref in refs}
    if owner is not None:
        ids.add(owner)
    for identifier in sorted(ids):
        try:
            await lock_learning(tx, identifier)
        except LearningNotFound:
            if identifier == owner:
                raise
            raise LearningConflict(
                f"Relationship target {identifier} no longer exists."
            ) from None


def _matches(revision: LearningRevision, request: LearningSubmission) -> bool:
    return (
        all(
            getattr(revision, key) == getattr(request, key)
            for key in GuidanceContent.model_fields
        )
        and any(
            citation.evidence.model_dump(include=set(EvidenceInput.model_fields))
            == request.evidence.model_dump(include=set(EvidenceInput.model_fields))
            for citation in revision.citations
        )
        and evidence_references(request)
        == tuple(
            EvidenceReference(
                source_id=c.evidence.source_id, quote=c.quote, stance=c.stance
            )
            for c in revision.citations
        )
    )


async def save_evidence(
    tx: AsyncManagedTransaction,
    evidence: EvidenceInput,
    now: datetime,
    *,
    actor_id: str | None,
) -> str:
    evidence_id = evidence_node_id(evidence.source_id)
    result = await tx.run(
        "MERGE (e:Evidence {id: $id}) "
        "ON CREATE SET e.source_id = $source_id, e.text = $text, e.created_at = $now, "
        "e.files = $files, e.context_json = $context, e.submitted_by = $actor "
        "RETURN e.source_id AS source_id, e.text AS text, coalesce(e.files, []) AS files, "
        "coalesce(e.context_json, '[]') AS context",
        id=evidence_id,
        source_id=evidence.source_id,
        text=evidence.text,
        files=list(evidence.files),
        context=json.dumps([c.model_dump() for c in evidence.context]),
        now=now,
        actor=actor_id,
    )
    row = await result.single(strict=True)
    if (
        row["source_id"] != evidence.source_id
        or row["text"] != evidence.text
        or tuple(row["files"]) != evidence.files
        or json.loads(row["context"]) != [c.model_dump() for c in evidence.context]
    ):
        raise LearningConflict(
            "That source ID already contains different evidence or file references. "
            "Use a new source ID for a new correction or excerpt."
        )
    result = await tx.run(
        "MATCH (e:Evidence {id: $id}) UNWIND $paths AS path "
        "MERGE (f:File {id: path}) MERGE (e)-[:REFERENCES]->(f)",
        id=evidence_id,
        paths=list(evidence.files),
    )
    await result.consume()
    return evidence_id


async def _append_revision(
    tx: AsyncManagedTransaction,
    learning_id: str,
    number: int,
    request: LearningSubmission,
    now: datetime,
    embedding: list[float],
    actor: Actor | None,
) -> Learning:
    actor_id = await record_actor(tx, actor)
    evidence_id = await save_evidence(tx, request.evidence, now, actor_id=actor_id)
    refs = evidence_references(request)
    await validate_citations(tx, refs)
    revision_id = str(uuid5(UUID(learning_id), str(number)))
    result = await tx.run(
        "MATCH (l:Learning {id: $learning_id}) "
        "CREATE (l)-[:HAS_REVISION]->(r:LearningRevision {"
        "id: $id, number: $number, guidance: $guidance, "
        "rationale: $rationale, created_at: $now, search_text: $search_text, embedding: $embedding, embedding_model: $model}) "
        "SET r += $content, r.primary_evidence_id = $evidence_id, r.created_by = $actor "
        "SET l.current_revision = $number, l.updated_at = $now",
        learning_id=learning_id,
        evidence_id=evidence_id,
        actor=actor_id,
        id=revision_id,
        number=number,
        guidance=request.guidance,
        rationale=request.rationale,
        content=request.model_dump(
            mode="json",
            include={
                "applicability",
                "limitation",
                "derivation",
                "rationale_derivation",
            },
        ),
        now=now,
        search_text=search_text(
            request.guidance,
            request.rationale,
            request.applicability,
            request.limitation,
        ),
        embedding=embedding,
        model=MODEL,
    )
    await result.consume()
    for ref in refs:
        query = (
            "MATCH (e:Evidence {id: $source}), (r:LearningRevision {id: $revision}) "
            "CREATE (e)-[:SUPPORTS {quote: $quote}]->(r)"
            if ref.stance == EvidenceStance.SUPPORTS
            else "MATCH (e:Evidence {id: $source}), (r:LearningRevision {id: $revision}) "
            "CREATE (e)-[:CHALLENGES {quote: $quote}]->(r)"
        )
        result = await tx.run(
            query,
            source=evidence_node_id(ref.source_id),
            revision=revision_id,
            quote=ref.quote,
        )
        await result.consume()
    await attach_context(tx, learning_id, revision_id, request)
    await attach_annotations(tx, revision_id, request.annotations)
    await mark_current_searchable(tx, learning_id)
    await refresh_target_annotations(tx, [learning_id])
    return await read_learning(tx, learning_id)


async def remember_learning(
    tx: AsyncManagedTransaction,
    request: RememberInput,
    now: datetime,
    embedding: list[float],
    *,
    actor: Actor | None,
    created_by: UUID | None,
    learning_id: str | None = None,
) -> Learning:
    require_owner(request.audience, created_by, actor)
    learning_id = learning_id or str(
        uuid5(NAMESPACE_URL, f"loregraph:learning:{request.evidence.source_id}")
    )
    await lock_link_targets(tx, request.exception_to + request.supersedes)
    result = await tx.run(
        "MERGE (l:Learning {id: $id}) "
        "ON CREATE SET l.status = $status, l.current_revision = 0, "
        "l.created_at = $now, l.updated_at = $now, l.created_by = $creator, l.audience = $audience "
        "SET l._write_lock = true REMOVE l._write_lock "
        "RETURN l.current_revision AS revision",
        id=learning_id,
        status=LearningStatus.ACTIVE.value,
        now=now,
        creator=str(created_by) if created_by is not None else None,
        audience=request.audience.value,
    )
    row = await result.single(strict=True)
    if row["revision"] == 0:
        if request.topic_names:
            await update_topics(
                tx,
                learning_id,
                TopicAssignment(
                    expected_topic_names=(), topic_names=request.topic_names
                ),
                actor=actor,
            )
        return await _append_revision(
            tx, learning_id, 1, request, now, embedding, actor
        )
    learning = await read_learning(tx, learning_id)
    require_owner(learning.audience, learning.created_by, actor)
    if learning.audience != request.audience or not _matches(
        learning.revisions[0], request
    ):
        raise LearningConflict(
            "That source ID already identifies a different submission. "
            "Use `revise` to change its guidance, or a new source ID for new evidence."
        )
    if request.topic_names:
        await require_topics(tx, list(request.topic_names))
    return learning


async def revise_learning(
    tx: AsyncManagedTransaction,
    learning_id: str,
    request: ReviseInput,
    now: datetime,
    embedding: list[float],
    *,
    actor: Actor | None,
) -> Learning:
    await lock_link_targets(
        tx, request.exception_to + request.supersedes, owner=learning_id
    )
    learning = await read_learning(tx, learning_id)
    require_owner(learning.audience, learning.created_by, actor)
    next_revision = request.expected_revision + 1
    if next_revision <= learning.current_revision:
        if _matches(learning.revisions[next_revision - 1], request):
            if assignment := request.topic_assignment:
                await require_topics(
                    tx, list(assignment.expected_topic_names + assignment.topic_names)
                )
            return learning
        raise LearningConflict("That revision has already changed. Inspect it again.")
    if request.expected_revision != learning.current_revision:
        raise LearningConflict(
            "The expected revision does not match. Inspect it again."
        )
    if learning.status == LearningStatus.RETIRED:
        raise LearningConflict("Retired learnings cannot be revised.")
    if request.topic_assignment is not None:
        topics = await update_topics(
            tx, learning_id, request.topic_assignment, actor=actor
        )
        learning = learning.model_copy(update={"topics": tuple(topics)})
    if _matches(learning.revisions[-1], request):
        return learning
    return await _append_revision(
        tx, learning_id, next_revision, request, now, embedding, actor
    )


async def retire_learning(
    tx: AsyncManagedTransaction,
    learning_id: str,
    request: RetireInput,
    now: datetime,
    *,
    actor: Actor | None,
) -> Learning:
    await lock_learning(tx, learning_id)
    learning = await read_learning(tx, learning_id)
    require_owner(learning.audience, learning.created_by, actor)
    if request.expected_revision != learning.current_revision:
        raise LearningConflict(
            "The expected revision does not match. Inspect it again."
        )
    if learning.status == LearningStatus.RETIRED:
        if learning.retirement_reason == request.reason:
            return learning
        raise LearningConflict(
            "That learning is already retired with a different reason."
        )
    result = await tx.run(
        "MATCH (l:Learning {id: $id}) "
        "SET l.status = $status, l.retired_at = $now, "
        "l.updated_at = $now, l.retirement_reason = $reason, l.retired_by = $actor",
        id=learning_id,
        status=LearningStatus.RETIRED.value,
        now=now,
        actor=await record_actor(tx, actor),
        reason=request.reason,
    )
    await result.consume()
    await mark_current_searchable(tx, learning_id)
    await refresh_target_annotations(tx, [learning_id])
    return await read_learning(tx, learning_id)


async def list_active_learnings(
    tx: AsyncManagedTransaction, audience: AudienceFilter
) -> list[ActiveLearning]:
    return [
        active_learning(row)
        for row in await active_rows(tx, audience=audience)
        if not row["superseded_by"]
    ]
