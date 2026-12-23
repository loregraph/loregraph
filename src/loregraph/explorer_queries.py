"""Bounded reads for the repository's learning explorer."""

from collections.abc import Iterator
from enum import StrEnum
from typing import Annotated, Any, Literal, LiteralString, cast
from uuid import UUID

from neo4j import AsyncSession, AsyncTransaction
from neo4j.exceptions import Neo4jError
from neo4j.graph import Node, Path, Relationship
from pydantic import BaseModel, Field, StringConstraints

from loregraph.db import Database
from loregraph.errors import LearningError, LearningNotFound
from loregraph.learnings.models import (
    Audience,
    LearningRef,
    LearningStatus,
    RiskLevel,
    ScopeTag,
    Topic,
)
from loregraph.learnings.search import FULLTEXT_CANDIDATES, fulltext_terms
from loregraph.learnings.topics import TOPIC_PROJECTION, topic_key


class Lifecycle(StrEnum):
    ACTIVE = "active"
    RETIRED = "retired"
    SUPERSEDED = "superseded"
    ALL = "all"


class CreatorFilter(StrEnum):
    UNKNOWN = "unknown"


class LearningFilters(BaseModel):
    q: str = Field(
        default="",
        max_length=200,
        description="Search active guidance and match exact topic names.",
    )
    file: str | None = Field(default=None, max_length=1024)
    module: str | None = Field(default=None, max_length=256)
    repository: bool = False
    risk: RiskLevel | None = None
    tag: ScopeTag | None = None
    topic: UUID | None = Field(
        default=None, description="Only include learnings about this topic."
    )
    creator: UUID | CreatorFilter | None = None
    audience: Audience | Literal["mine"] | None = None
    status: Lifecycle = Lifecycle.ACTIVE
    offset: int = Field(default=0, ge=0)


class LearningSummary(BaseModel):
    id: UUID
    audience: Audience
    created_by: UUID | None
    revision: int
    guidance: str
    applicability: str | None
    files: list[str]
    modules: list[str]
    status: Lifecycle
    risks: list[RiskLevel]
    tags: list[ScopeTag]
    topics: list[Topic]


class LearningPage(BaseModel):
    items: list[LearningSummary]
    next_offset: int | None


class NodeKind(StrEnum):
    REVISION = "revision"
    EVIDENCE = "evidence"
    FILE = "file"
    MODULE = "module"
    TOPIC = "topic"


class GraphNode(BaseModel):
    id: str
    kind: NodeKind
    label: str
    ref: LearningRef | None = None


class GraphRelationship(StrEnum):
    APPLIES_TO = "APPLIES_TO"
    ANNOTATES = "ANNOTATES"
    SUPPORTS = "SUPPORTS"
    CHALLENGES = "CHALLENGES"
    REFERENCES = "REFERENCES"
    EXCEPTION_TO = "EXCEPTION_TO"
    SUPERSEDES = "SUPERSEDES"
    ABOUT = "ABOUT"


class GraphNeighbor(BaseModel):
    node: GraphNode
    relation: GraphRelationship
    incoming: bool


class GraphNodeDetails(BaseModel):
    attributed_to: UUID | None = Field(
        description="Actor who saved the revision or submitted the evidence."
    )
    tags: list[ScopeTag] = Field(
        description="Scope tags on this revision, file, or module."
    )
    topics: list[Topic] = Field(description="Topics assigned to the learning.")


class GraphPage(BaseModel):
    center: GraphNode
    details: GraphNodeDetails
    neighbors: list[GraphNeighbor]
    next_offset: int | None


class GraphEdge(BaseModel):
    source: str = Field(description="Source node key, in kind/id form.")
    target: str = Field(description="Target node key, in kind/id form.")
    relation: GraphRelationship


class GraphNetwork(BaseModel):
    nodes: list[GraphNode]
    relationships: list[GraphEdge]


class GraphQuery(BaseModel):
    statement: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8192)
    ] = Field(
        description="A read-only Cypher statement returning nodes, relationships, or paths."
    )


_BROWSE_CURRENT: LiteralString = """
MATCH (l:Learning)-[:HAS_REVISION]->(r:LearningRevision)
WHERE r.number = l.current_revision
WITH l, r, 0.0 AS score, 0 AS topic_match
"""
_TOPIC_SEARCH_MATCH: LiteralString = """
MATCH (:Topic {key: $topic_key})<-[:ABOUT]-(l:Learning)-[:HAS_REVISION]->(r:SearchableRevision)
WHERE r.number = l.current_revision
RETURN l, r, 0.0 AS score, 1 AS topic_match
"""
_TOPIC_SEARCH_CURRENT: LiteralString = "CALL () { " + _TOPIC_SEARCH_MATCH + " } "
_SEARCH_CURRENT: LiteralString = (
    "CALL () { "
    + FULLTEXT_CANDIDATES
    + """
MATCH (l:Learning)-[:HAS_REVISION]->(r)
WHERE r.number = l.current_revision
RETURN l, r, score, 0 AS topic_match
UNION ALL
"""
    + _TOPIC_SEARCH_MATCH
    + """
}
WITH l, r, max(score) AS score, max(topic_match) AS topic_match
"""
)
_LIST_QUERY: LiteralString = """
WITH l, r, score, topic_match, CASE
    WHEN l.status = $retired THEN $retired
    WHEN EXISTS { (:LearningRevision)-[:SUPERSEDES]->(r) } THEN $superseded
    ELSE $active
END AS status,
[(r)-[:APPLIES_TO]->(f:File) | f.id] AS files,
[(r)-[:APPLIES_TO]->(m:Module) | m.id] AS modules
WHERE ($status = $all OR status = $status)
  AND ($file IS NULL OR $file IN files OR EXISTS {
    (r)-[:HAS_ANNOTATION]->(:ScopeAnnotation)-[:APPLIES_TO]->(:File {id: $file})
  })
  AND ($module IS NULL OR $module IN modules OR EXISTS {
    (r)-[:HAS_ANNOTATION]->(:ScopeAnnotation)-[:APPLIES_TO]->(:Module {id: $module})
  })
  AND ($creator IS NULL OR ($creator = $unknown AND l.created_by IS NULL) OR l.created_by = $creator)
  AND ($audience IS NULL OR coalesce(l.audience, 'shared') = $audience
       OR ($audience = 'mine' AND l.audience = 'personal' AND l.created_by = $actor_id))
  AND ($topic IS NULL OR EXISTS { (l)-[:ABOUT]->(:Topic {id: $topic}) })
  AND (NOT $repository OR (size(files) = 0 AND size(modules) = 0))
  AND (($risk IS NULL AND $tag IS NULL) OR EXISTS {
    MATCH (r)-[:HAS_ANNOTATION]->(a:ScopeAnnotation)
    WHERE ($risk IS NULL OR a.risk_level = $risk)
      AND ($tag IS NULL OR $tag IN a.tags)
      AND ($file IS NULL OR EXISTS { (a)-[:APPLIES_TO]->(:File {id: $file}) })
      AND ($module IS NULL OR EXISTS { (a)-[:APPLIES_TO]->(:Module {id: $module}) })
  })
RETURN l.id AS id, r.number AS revision, r.guidance AS guidance, r.applicability AS applicability,
       files, modules, status, coalesce(l.audience, 'shared') AS audience, l.created_by AS created_by,
       [(l)-[:ABOUT]->(t:Topic) | t {.id, .name, .description}] AS topics,
       [(r)-[:HAS_ANNOTATION]->(a:ScopeAnnotation) WHERE a.risk_level IS NOT NULL | a.risk_level] AS risks,
       [(r)-[:HAS_ANNOTATION]->(a:ScopeAnnotation) | a.tags] AS annotation_tags
ORDER BY topic_match DESC, score DESC, l.updated_at DESC, l.id
SKIP $offset LIMIT $limit
"""


_LIST_SIZE = 25
_NEIGHBORS_SIZE = 39


async def browse(
    database: Database, filters: LearningFilters, *, actor_id: UUID | None = None
) -> LearningPage:
    query = filters.q.strip()
    terms = fulltext_terms(query)
    candidates = _BROWSE_CURRENT
    if terms:
        candidates = _SEARCH_CURRENT
    elif query:
        candidates = _TOPIC_SEARCH_CURRENT
    async with database.session() as session:
        rows = await (
            await session.run(
                candidates + _LIST_QUERY,
                **filters.model_dump(mode="json", exclude={"q"}),
                actor_id=str(actor_id) if actor_id else None,
                terms=terms,
                topic_key=topic_key(query),
                unknown=CreatorFilter.UNKNOWN.value,
                active=LearningStatus.ACTIVE.value,
                retired=LearningStatus.RETIRED.value,
                superseded=Lifecycle.SUPERSEDED.value,
                all=Lifecycle.ALL.value,
                limit=_LIST_SIZE + 1,
            )
        ).data()
    return LearningPage(
        items=[
            LearningSummary.model_validate(
                {
                    **row,
                    "risks": sorted(set(row["risks"])),
                    "tags": sorted(
                        {tag for tags in row["annotation_tags"] if tags for tag in tags}
                    ),
                }
            )
            for row in rows[:_LIST_SIZE]
        ],
        next_offset=filters.offset + _LIST_SIZE if len(rows) > _LIST_SIZE else None,
    )


# The match fragments come from fixed labels. Node identifiers are parameters.
_GRAPH_MATCH: dict[NodeKind, LiteralString] = {
    NodeKind.REVISION: """
        MATCH (l:Learning {id: $id})-[:HAS_REVISION]->(center:LearningRevision {number: $revision})
        WITH center, {learning_id: l.id, revision: center.number} AS center_ref, l
    """,
    NodeKind.EVIDENCE: """
        MATCH (center:Evidence {id: $id}) WITH center, null AS center_ref, null AS l
    """,
    NodeKind.FILE: """
        MATCH (center:File {id: $id}) WITH center, null AS center_ref, null AS l
    """,
    NodeKind.MODULE: """
        MATCH (center:Module {id: $id}) WITH center, null AS center_ref, null AS l
    """,
    NodeKind.TOPIC: """
        MATCH (center:Topic {id: $id}) WITH center, null AS center_ref, null AS l
    """,
}
_NETWORK_MATCH: LiteralString = """
MATCH (center:LearningRevision|Evidence|File|Module|Topic)
WHERE $identifiers IS NULL OR elementId(center) IN $identifiers
OPTIONAL MATCH (owner:Learning)-[:HAS_REVISION]->(center:LearningRevision)
WITH center, CASE WHEN owner IS NULL THEN null
     ELSE {learning_id: owner.id, revision: center.number} END AS center_ref
"""
_GRAPH_CENTER: LiteralString = """
RETURN center.id AS center_id, labels(center) AS center_labels,
       elementId(center) AS center_element_id,
       coalesce(center.guidance, center.source_id, center.name, center.id) AS center_label,
       center_ref,
       COLLECT {
           CALL (center) {
               MATCH (center)-[edge:SUPPORTS|CHALLENGES|APPLIES_TO|EXCEPTION_TO|SUPERSEDES|REFERENCES]-(neighbor)
               WHERE neighbor:LearningRevision OR neighbor:Evidence OR neighbor:File OR neighbor:Module
               RETURN neighbor, type(edge) AS relation, startNode(edge) <> center AS incoming
               UNION
               MATCH (center:LearningRevision)-[:HAS_ANNOTATION]->(:ScopeAnnotation)-[:APPLIES_TO]->(neighbor)
               RETURN neighbor, $annotation AS relation, false AS incoming
               UNION
               MATCH (center)<-[:APPLIES_TO]-(:ScopeAnnotation)<-[:HAS_ANNOTATION]-(neighbor:LearningRevision)
               WHERE center:File OR center:Module
               RETURN neighbor, $annotation AS relation, true AS incoming
               UNION
               MATCH (center:LearningRevision)<-[:HAS_REVISION]-(learning:Learning)-[:ABOUT]->(neighbor:Topic)
               WHERE center.number = learning.current_revision
               RETURN neighbor, $about AS relation, false AS incoming
               UNION
               MATCH (center:Topic)<-[:ABOUT]-(learning:Learning)-[:HAS_REVISION]->(neighbor:LearningRevision)
               WHERE neighbor.number = learning.current_revision
               RETURN neighbor, $about AS relation, true AS incoming
           }
           WITH neighbor, relation, incoming
"""
_PAGE_CONNECTIONS: LiteralString = """
           ORDER BY CASE WHEN neighbor:Evidence THEN 1 ELSE 0 END, relation, neighbor.id, incoming
           SKIP $offset LIMIT $limit
           OPTIONAL MATCH (holder:Learning)-[:HAS_REVISION]->(neighbor:LearningRevision)
           RETURN {
               relation: relation, incoming: incoming,
               id: neighbor.id, labels: labels(neighbor),
               label: coalesce(neighbor.guidance, neighbor.source_id, neighbor.name, neighbor.id),
               ref: CASE WHEN holder IS NULL THEN null
                    ELSE {learning_id: holder.id, revision: neighbor.number} END
           } AS connection
       } AS connections
"""
_PAGE_DETAILS: LiteralString = (
    """, {
        attributed_to: coalesce(center.created_by, center.submitted_by),
        tags: CASE WHEN center:LearningRevision THEN COLLECT {
            MATCH (center)-[:HAS_ANNOTATION]->(assessment:ScopeAnnotation)
            UNWIND assessment.tags AS tag
            RETURN DISTINCT tag ORDER BY tag
        } ELSE coalesce(center.tags, []) END,
        topics: """
    + TOPIC_PROJECTION
    + "} AS details"
)
_NETWORK_CONNECTIONS: LiteralString = """
           WHERE NOT incoming
             AND ($identifiers IS NULL OR elementId(neighbor) IN $identifiers)
           RETURN {
               id: neighbor.id, element_id: elementId(neighbor),
               labels: labels(neighbor), relation: relation
           } AS connection
       } AS connections
"""


_NODE_LABELS = {
    "LearningRevision": NodeKind.REVISION,
    "Evidence": NodeKind.EVIDENCE,
    "File": NodeKind.FILE,
    "Module": NodeKind.MODULE,
    "Topic": NodeKind.TOPIC,
}


def _node_kind(labels: list[str]) -> NodeKind:
    return next(_NODE_LABELS[label] for label in labels if label in _NODE_LABELS)


def _graph_node(
    identifier: str, kind: NodeKind, label: str, ref: dict[str, Any] | None
) -> GraphNode:
    return GraphNode(
        id=identifier,
        kind=kind,
        label=label,
        ref=LearningRef.model_validate(ref) if ref else None,
    )


def _neighborhood(
    row: dict[str, Any], kind: NodeKind, offset: int, page_size: int
) -> GraphPage:
    connections = row["connections"]
    return GraphPage(
        center=_graph_node(
            row["center_id"], kind, row["center_label"], row["center_ref"]
        ),
        details=GraphNodeDetails.model_validate(row["details"]),
        neighbors=[
            GraphNeighbor(
                node=_graph_node(
                    link["id"],
                    _node_kind(link["labels"]),
                    link["label"],
                    link["ref"],
                ),
                relation=link["relation"],
                incoming=link["incoming"],
            )
            for link in connections[:page_size]
        ],
        next_offset=offset + page_size if len(connections) > page_size else None,
    )


async def graph_page(
    database: Database,
    *,
    kind: NodeKind,
    identifier: str,
    revision: int | None,
    offset: int,
) -> GraphPage:
    async with database.session() as session:
        row = await (
            await session.run(
                _GRAPH_MATCH[kind] + _GRAPH_CENTER + _PAGE_CONNECTIONS + _PAGE_DETAILS,
                annotation=GraphRelationship.ANNOTATES.value,
                about=GraphRelationship.ABOUT.value,
                id=identifier,
                revision=revision,
                offset=offset,
                limit=_NEIGHBORS_SIZE + 1,
            )
        ).single()
    if row is None:
        raise LearningNotFound("This graph node was not found.")
    return _neighborhood(row.data(), kind, offset, _NEIGHBORS_SIZE)


async def _read_network(
    session: AsyncSession | AsyncTransaction,
    identifiers: set[str] | None = None,
    edges: set[tuple[str, str, str]] | None = None,
) -> GraphNetwork:
    rows = await (
        await session.run(
            _NETWORK_MATCH + _GRAPH_CENTER + _NETWORK_CONNECTIONS,
            annotation=GraphRelationship.ANNOTATES.value,
            about=GraphRelationship.ABOUT.value,
            identifiers=list(identifiers) if identifiers is not None else None,
        )
    ).data()
    nodes = []
    relationships = []
    for row in rows:
        node = _graph_node(
            row["center_id"],
            _node_kind(row["center_labels"]),
            row["center_label"],
            row["center_ref"],
        )
        nodes.append(node)
        source = f"{node.kind}/{node.id}"
        relationships.extend(
            GraphEdge(
                source=source,
                target=f"{_node_kind(link['labels'])}/{link['id']}",
                relation=link["relation"],
            )
            for link in row["connections"]
            if edges is None
            or (row["center_element_id"], link["relation"], link["element_id"]) in edges
        )
    return GraphNetwork(nodes=nodes, relationships=relationships)


async def graph_network(database: Database) -> GraphNetwork:
    async with database.session() as session:
        return await _read_network(session)


_QUERY_MAX_ROWS = 5000
_QUERY_TIMEOUT_SECONDS = 5.0


def _graph_entities(value: object) -> Iterator[Node | Relationship]:
    if isinstance(value, Node | Relationship):
        yield value
    elif isinstance(value, Path):
        yield from value.nodes
        yield from value.relationships
    elif isinstance(value, dict):
        for child in value.values():
            yield from _graph_entities(child)
    elif isinstance(value, list | tuple):
        for child in value:
            yield from _graph_entities(child)


async def query_graph(database: Database, query: GraphQuery) -> GraphNetwork:
    """Plan operator-supplied Cypher, then run read queries in a rolled-back transaction."""
    # This loopback-only route intentionally accepts Cypher as input for Neo4j.
    statement = cast(LiteralString, query.statement)
    identifiers: set[str] = set()
    relationships: set[tuple[str, str, str]] = set()
    try:
        async with (
            database.session() as session,
            await session.begin_transaction(timeout=_QUERY_TIMEOUT_SECONDS) as tx,
        ):
            plan = await (await tx.run("EXPLAIN " + statement)).consume()
            if plan.query_type != "r":
                raise LearningError("Use a read-only Cypher query.")
            result = await tx.run(statement)
            rows = 0
            async for record in result:
                rows += 1
                if rows > _QUERY_MAX_ROWS:
                    raise LearningError(
                        f"Query returned more than {_QUERY_MAX_ROWS:,} rows. Add a LIMIT or narrow the match."
                    )
                for entity in _graph_entities(record.values()):
                    if isinstance(entity, Node):
                        identifiers.add(entity.element_id)
                    else:
                        start, end = entity.nodes
                        if start is not None and end is not None:
                            identifiers.update((start.element_id, end.element_id))
                            relationships.add(
                                (start.element_id, entity.type, end.element_id)
                            )
            graph = await _read_network(tx, identifiers, relationships or None)
            await tx.rollback()
            return graph
    except Neo4jError as exc:
        raise LearningError(exc.message or "Neo4j could not run this query.") from exc
