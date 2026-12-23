"""Revision-owned assessments and rebuildable summaries on scope nodes."""

from pathlib import PurePosixPath
from uuid import UUID, uuid5

from neo4j import AsyncManagedTransaction

from loregraph.errors import LearningNotFound
from loregraph.learnings.models import (
    LearningRef,
    ModuleInput,
    RecalledAnnotation,
    RecalledLearning,
    RiskLevel,
    ScopeAnnotation,
    ScopeKind,
    ScopeMatch,
)


async def attach_annotations(
    tx: AsyncManagedTransaction,
    revision_id: str,
    annotations: tuple[ScopeAnnotation, ...],
) -> None:
    for index, annotation in enumerate(annotations):
        result = await tx.run(
            "MATCH (m:Module) WHERE m.id IN $names RETURN m.id AS id",
            names=list(annotation.scope.modules),
        )
        missing = set(annotation.scope.modules) - {r["id"] for r in await result.data()}
        if missing:
            raise LearningNotFound(
                f"Define these modules first: {', '.join(sorted(missing))}."
            )
        annotation_id = str(uuid5(UUID(revision_id), f"annotation:{index}"))
        result = await tx.run(
            "MATCH (r:LearningRevision {id: $revision}) "
            "CREATE (r)-[:HAS_ANNOTATION]->(a:ScopeAnnotation {id: $id}) SET a += $properties "
            "WITH a UNWIND $files AS path MERGE (f:File {id: path}) CREATE (a)-[:APPLIES_TO]->(f)",
            revision=revision_id,
            id=annotation_id,
            properties=annotation.model_dump(mode="json", exclude={"scope"}),
            files=list(annotation.scope.files),
        )
        await result.consume()
        result = await tx.run(
            "MATCH (a:ScopeAnnotation {id: $id}) UNWIND $names AS name "
            "MATCH (m:Module {id: name}) CREATE (a)-[:APPLIES_TO]->(m)",
            id=annotation_id,
            names=list(annotation.scope.modules),
        )
        await result.consume()


async def refresh_target_annotations(
    tx: AsyncManagedTransaction, learning_ids: list[str] | None = None
) -> None:
    """Summarize direct assignments; recall evaluates conditions and module membership.

    With learning IDs, refresh only the files and modules annotated by a revision
    of those learnings or by a revision one of them supersedes. Without IDs,
    rebuild every summary.
    """
    targets = (
        "MATCH (t) WHERE t:File OR t:Module "
        if learning_ids is None
        else "UNWIND $ids AS id "
        "MATCH (:Learning {id: id})-[:HAS_REVISION]->(owned:LearningRevision) "
        "OPTIONAL MATCH (owned)-[:SUPERSEDES]->(replaced:LearningRevision) "
        "WITH collect(owned) + collect(replaced) AS revisions "
        "UNWIND revisions AS revision "
        "MATCH (revision)-[:HAS_ANNOTATION]->(:ScopeAnnotation)-[:APPLIES_TO]->(t) "
        "WITH DISTINCT t "
    )
    result = await tx.run(
        targets
        + "OPTIONAL MATCH (r:SearchableRevision)-[:HAS_ANNOTATION]->(a:ScopeAnnotation)-[:APPLIES_TO]->(t) "
        "WHERE NOT EXISTS { (:Learning {audience: 'personal'})-[:HAS_REVISION]->(r) } "
        "WITH t, collect(a) AS annotations, collect(DISTINCT r.id) AS sources "
        "SET t.annotation_revision_ids = sources, "
        "t.risk_level = CASE WHEN any(a IN annotations WHERE a.risk_level = $high) THEN $high "
        "WHEN any(a IN annotations WHERE a.risk_level = $medium) THEN $medium "
        "WHEN any(a IN annotations WHERE a.risk_level = $low) THEN $low ELSE null END, "
        "t.tags = reduce(tags = [], a IN annotations | "
        "reduce(acc = tags, tag IN a.tags | CASE WHEN tag IN acc THEN acc ELSE acc + tag END))",
        ids=learning_ids,
        high=RiskLevel.HIGH.value,
        medium=RiskLevel.MEDIUM.value,
        low=RiskLevel.LOW.value,
    )
    await result.consume()


def matched_annotations(
    learnings: list[RecalledLearning], modules: list[ModuleInput]
) -> list[RecalledAnnotation]:
    definitions = {module.name: module.patterns for module in modules}
    output = []
    for learning in learnings:
        for annotation in learning.annotations:
            matches = []
            # Respect the parent learning's scope and any per-file exceptions.
            for path in sorted({match.file for match in learning.matches}):
                if path in annotation.scope.files:
                    matches.append(ScopeMatch(file=path, kind=ScopeKind.FILE))
                for module in annotation.scope.modules:
                    for pattern in definitions.get(module, ()):
                        if PurePosixPath(path).full_match(pattern, case_sensitive=True):
                            matches.append(
                                ScopeMatch(
                                    file=path,
                                    kind=ScopeKind.MODULE,
                                    module=module,
                                    pattern=pattern,
                                )
                            )
            if matches:
                output.append(
                    RecalledAnnotation(
                        **annotation.model_dump(),
                        learning=LearningRef(
                            learning_id=learning.id, revision=learning.revision
                        ),
                        guidance=learning.guidance,
                        audience=learning.audience,
                        created_by=learning.created_by,
                        matches=matches,
                    )
                )
    priorities = {RiskLevel.HIGH: 0, RiskLevel.MEDIUM: 1, RiskLevel.LOW: 2, None: 3}
    return sorted(
        output,
        key=lambda a: (priorities[a.risk_level], str(a.learning.learning_id), a.reason),
    )
