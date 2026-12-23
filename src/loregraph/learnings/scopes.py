"""Persist explicit scope links and named module definitions."""

from typing import Any, LiteralString
from uuid import UUID

from neo4j import AsyncManagedTransaction

from loregraph.db import Database
from loregraph.errors import LearningConflict, LearningNotFound
from loregraph.learnings.audience import AUDIENCE_MATCH, AudienceFilter
from loregraph.learnings.models import (
    ActiveLearning,
    LearningRelation,
    LearningStatus,
    LearningSubmission,
    ModuleInput,
)
from loregraph.learnings.topics import TOPIC_PROJECTION

REVISION_PROJECTION: LiteralString = """r {
    .*,
    annotations: [(r)-[:HAS_ANNOTATION]->(a:ScopeAnnotation) | a {
        .tags, .risk_level, .derivation, .reason, .applicability, .limitation,
        scope: {files: [(a)-[:APPLIES_TO]->(af:File) | af.id],
                modules: [(a)-[:APPLIES_TO]->(am:Module) | am.id]}
    }],
    scope: {
        files: [(r)-[:APPLIES_TO]->(f:File) | f.id],
        modules: [(r)-[:APPLIES_TO]->(m:Module) | m.id]
    },
    exception_to: [(r)-[:EXCEPTION_TO]->(target:LearningRevision)<-[:HAS_REVISION]-(owner:Learning)
        | {learning_id: owner.id, revision: target.number}],
    supersedes: [(r)-[:SUPERSEDES]->(target:LearningRevision)<-[:HAS_REVISION]-(owner:Learning)
        | {learning_id: owner.id, revision: target.number}]
}"""

EVIDENCE_PROJECTION: LiteralString = """e {
    .*, files: [(e)-[:REFERENCES]->(f:File) | f.id]
}"""


async def read_modules(tx: AsyncManagedTransaction) -> list[ModuleInput]:
    result = await tx.run(
        "MATCH (m:Module) RETURN m.id AS name, m.patterns AS patterns ORDER BY name"
    )
    return [ModuleInput.model_validate(row) for row in await result.data()]


async def _set_module(tx: AsyncManagedTransaction, module: ModuleInput) -> ModuleInput:
    result = await tx.run(
        "MERGE (m:Module {id: $name}) SET m.patterns = $patterns",
        name=module.name,
        patterns=list(module.patterns),
    )
    await result.consume()
    return module


class ModuleStore:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def set(self, module: ModuleInput) -> ModuleInput:
        async with self.database.session() as session:
            return await session.execute_write(_set_module, module)

    async def list(self) -> list[ModuleInput]:
        async with self.database.session() as session:
            return await session.execute_read(read_modules)


async def attach_context(
    tx: AsyncManagedTransaction,
    learning_id: str,
    revision_id: str,
    request: LearningSubmission,
) -> None:
    result = await tx.run(
        "MATCH (m:Module) WHERE m.id IN $names RETURN m.id AS name",
        names=list(request.scope.modules),
    )
    found = {row["name"] for row in await result.data()}
    missing = set(request.scope.modules) - found
    if missing:
        raise LearningNotFound(
            f"Define these modules first: {', '.join(sorted(missing))}."
        )
    result = await tx.run(
        "MATCH (r:LearningRevision {id: $id}) "
        "UNWIND $paths AS path MERGE (f:File {id: path}) "
        "CREATE (r)-[:APPLIES_TO]->(f)",
        id=revision_id,
        paths=list(request.scope.files),
    )
    await result.consume()
    result = await tx.run(
        "MATCH (r:LearningRevision {id: $id}) "
        "UNWIND $names AS name MATCH (m:Module {id: name}) "
        "CREATE (r)-[:APPLIES_TO]->(m)",
        id=revision_id,
        names=list(request.scope.modules),
    )
    await result.consume()
    for relation, refs in (
        (LearningRelation.EXCEPTION_TO, request.exception_to),
        (LearningRelation.SUPERSEDES, request.supersedes),
    ):
        if not refs:
            continue
        if any(ref.learning_id == UUID(learning_id) for ref in refs):
            raise LearningConflict(
                "Use revisions to change a learning; links must target another learning."
            )
        result = await tx.run(
            "MATCH (source:Learning {id: $learning_id}) UNWIND $refs AS ref "
            "OPTIONAL MATCH (l:Learning {id: ref.learning_id})-[:HAS_REVISION]->(r:LearningRevision) "
            "WHERE r.number = ref.revision AND ("
            "($retain_supersession AND EXISTS { "
            "(:Learning {id: $learning_id})-[:HAS_REVISION]->(:LearningRevision)-[:SUPERSEDES]->(r) }) "
            "OR (l.current_revision = ref.revision AND l.status = $active "
            "AND NOT EXISTS { (:LearningRevision)-[:SUPERSEDES]->(r) })) "
            "RETURN ref, r.id AS id, "
            "coalesce(source.audience, 'shared') = coalesce(l.audience, 'shared') "
            "AND (coalesce(l.audience, 'shared') = 'shared' OR l.created_by = source.created_by) AS same_audience",
            refs=[ref.model_dump(mode="json") for ref in refs],
            active=LearningStatus.ACTIVE.value,
            retain_supersession=relation == LearningRelation.SUPERSEDES,
            learning_id=learning_id,
        )
        targets = await result.data()
        for target in targets:
            if target["id"] is None:
                ref = target["ref"]
                raise LearningConflict(
                    f"Target {ref['learning_id']}@{ref['revision']} must be current, active, "
                    "and not superseded. Inspect it again."
                )
            if not target["same_audience"]:
                raise LearningConflict(
                    "Overrides must link shared learnings or one person's own preferences."
                )
        if relation == LearningRelation.EXCEPTION_TO:
            query = (
                "MATCH (r:LearningRevision {id: $id}) UNWIND $targets AS target_id "
                "MATCH (target:LearningRevision {id: target_id}) CREATE (r)-[:EXCEPTION_TO]->(target)"
            )
        else:
            query = (
                "MATCH (r:LearningRevision {id: $id}) UNWIND $targets AS target_id "
                "MATCH (target:LearningRevision {id: target_id}) CREATE (r)-[:SUPERSEDES]->(target)"
            )
        result = await tx.run(
            query, id=revision_id, targets=[target["id"] for target in targets]
        )
        await result.consume()


async def active_rows(
    tx: AsyncManagedTransaction,
    files: tuple[str, ...] | None = None,
    modules: tuple[str, ...] = (),
    *,
    audience: AudienceFilter,
    learning_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    result = await tx.run(
        "MATCH (l:Learning {status: $active})-[:HAS_REVISION]->(r:LearningRevision) "
        "WHERE r.number = l.current_revision AND ($learning_ids IS NULL OR l.id IN $learning_ids) "
        f"AND {AUDIENCE_MATCH} "
        "AND ($all_scopes "
        "OR NOT EXISTS { (r)-[:APPLIES_TO]->() } "
        "OR EXISTS { MATCH (r)-[:APPLIES_TO]->(f:File) WHERE f.id IN $files } "
        "OR EXISTS { MATCH (r)-[:APPLIES_TO]->(m:Module) WHERE m.id IN $modules }) "
        "MATCH (e:Evidence)-[link:SUPPORTS|CHALLENGES]->(r) "
        "WITH l, r, e, link ORDER BY e.source_id "
        "WITH l, r, collect(e.id) AS evidence_ids, "
        "sum(CASE WHEN type(link) = 'SUPPORTS' THEN 1 ELSE 0 END) AS supporting_sources, "
        "sum(CASE WHEN type(link) = 'CHALLENGES' THEN 1 ELSE 0 END) AS challenging_sources "
        "RETURN l.id AS id, coalesce(l.audience, 'shared') AS audience, l.created_by AS created_by, "
        "coalesce(r.primary_evidence_id, evidence_ids[0]) AS evidence_id, "
        "evidence_ids, supporting_sources, challenging_sources, "
        + REVISION_PROJECTION
        + " AS revision, "
        + TOPIC_PROJECTION
        + " AS topics, "
        "[(owner:Learning)-[:HAS_REVISION]->(replacement:LearningRevision)-[:SUPERSEDES]->(r) "
        "| {learning_id: owner.id, revision: replacement.number}] AS superseded_by "
        "ORDER BY l.created_at, l.id",
        active=LearningStatus.ACTIVE.value,
        learning_ids=learning_ids,
        all_scopes=files is None,
        files=list(files or ()),
        modules=list(modules),
        parameters=audience.parameters(),
    )
    return await result.data()


def active_learning(row: dict[str, Any]) -> ActiveLearning:
    return ActiveLearning.model_validate(
        {
            **row["revision"],
            "id": row["id"],
            "audience": row["audience"],
            "created_by": row["created_by"],
            "revision": row["revision"]["number"],
            "evidence_id": row["evidence_id"],
            "evidence_ids": row["evidence_ids"],
            "supporting_sources": row["supporting_sources"],
            "challenging_sources": row["challenging_sources"],
            "topics": row["topics"],
        }
    )
