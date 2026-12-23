"""Index active revisions and combine independently ranked retrieval channels."""

import json
import re
from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import Any, LiteralString
from uuid import UUID

from neo4j import AsyncManagedTransaction

from loregraph.embeddings import MODEL, Embedder, search_text
from loregraph.errors import LearningError
from loregraph.learnings.audience import AUDIENCE_MATCH, AudienceFilter
from loregraph.learnings.models import (
    Audience,
    LearningRelation,
    LearningStatus,
    RecalledConflict,
    RecalledLearning,
    RecallInput,
    RecallResult,
    RetrievalChannel,
    RetrievalMatch,
    ScopeKind,
    ScopeMatch,
)
from loregraph.learnings.recall import recall as graph_recall
from loregraph.learnings.scopes import active_learning, active_rows
from loregraph.learnings.topics import require_topics

MAX_QUERY_TERMS = 64
# Cosine similarity below this is treated as unrelated text.
MIN_VECTOR_SCORE = 0.55
# Neo4j cosine score for the current BGE model. One strong match can establish
# the task for a file whose other rules describe complementary constraints.
MIN_SCOPED_TASK_SCORE = 0.82
# Reciprocal rank fusion: each channel adds 1 / (RANK_FUSION_K + rank), so no
# single channel's top hit outweighs agreement between channels.
RANK_FUSION_K = 60
# Each channel returns limit * SEARCH_CANDIDATES_PER_RESULT candidates, and at
# least MIN_SEARCH_CANDIDATES, before fusion picks the final results.
SEARCH_CANDIDATES_PER_RESULT = 5
MIN_SEARCH_CANDIDATES = 40
MAX_RESERVED_CHARS = 2400
FULLTEXT_CANDIDATES: LiteralString = (
    "CALL db.index.fulltext.queryNodes('loregraph_learning_text', $terms) "
    "YIELD node AS r, score "
)


async def mark_current_searchable(
    tx: AsyncManagedTransaction, learning_id: str
) -> None:
    result = await tx.run(
        "MATCH (l:Learning {id: $id})-[:HAS_REVISION]->(r:LearningRevision) "
        "REMOVE r:SearchableRevision",
        id=learning_id,
    )
    await result.consume()
    result = await tx.run(
        "MATCH (l:Learning {id: $id})-[:HAS_REVISION]->(r:LearningRevision) "
        "WHERE l.status = $active AND r.number = l.current_revision "
        "AND NOT EXISTS { (:LearningRevision)-[:SUPERSEDES]->(r) } "
        "SET r:SearchableRevision "
        "WITH r OPTIONAL MATCH (r)-[:SUPERSEDES]->(old:LearningRevision) "
        "REMOVE old:SearchableRevision",
        id=learning_id,
        active=LearningStatus.ACTIVE.value,
    )
    await result.consume()


def fulltext_terms(text: str) -> str:
    """Match any word of the text; quoting keeps Lucene syntax in it literal."""
    words = dict.fromkeys(re.findall(r"\w+", text.lower()))
    return " OR ".join(f'"{word}"' for word in list(words)[:MAX_QUERY_TERMS])


async def _index_hits(
    tx: AsyncManagedTransaction,
    search: LiteralString,
    limit: int,
    audience: AudienceFilter,
    **parameters: Any,
) -> list[tuple[UUID, float]]:
    # SEARCH applies its limit before joining the learning's owner. Widen the
    # window only when other people's preferences displaced eligible matches.
    window = limit
    while True:
        result = await tx.run(
            "MATCH (r:SearchableRevision) "
            + search
            + "MATCH (l:Learning)-[:HAS_REVISION]->(r) "
            f"RETURN CASE WHEN {AUDIENCE_MATCH} THEN l.id END AS id, score "
            "ORDER BY score DESC, id",
            parameters=audience.parameters(),
            window=window,
            **parameters,
        )
        matches: list[tuple[UUID, float]] = []
        count = 0
        async for row in result:
            count += 1
            if row["id"]:
                matches.append((UUID(row["id"]), row["score"]))
                if len(matches) == limit:
                    await result.consume()
                    return matches
        if count < window:
            return matches
        window *= 2


async def search_hits(
    tx: AsyncManagedTransaction,
    query: str,
    vector: list[float],
    limit: int,
    audience: AudienceFilter,
    eligible_ids: list[str] | None = None,
) -> dict[RetrievalChannel, list[tuple[UUID, float]]]:
    lexical = fulltext_terms(query)
    hits: dict[RetrievalChannel, list[tuple[UUID, float]]] = {}
    if eligible_ids == []:
        return hits
    if eligible_ids is None and audience.shared:
        if lexical:
            hits[RetrievalChannel.KEYWORD] = await _index_hits(
                tx,
                "SEARCH r IN (FULLTEXT INDEX loregraph_learning_text FOR $terms LIMIT $window) SCORE AS score ",
                limit,
                audience,
                terms=lexical,
            )
        hits[RetrievalChannel.VECTOR] = await _index_hits(
            tx,
            "SEARCH r IN (VECTOR INDEX loregraph_learning_vector FOR $vector LIMIT $window) SCORE AS score "
            "WHERE r.embedding_model = $model AND score >= $min_score ",
            limit,
            audience,
            vector=vector,
            model=MODEL,
            min_score=MIN_VECTOR_SCORE,
        )
        return hits
    if lexical:
        result = await tx.run(
            FULLTEXT_CANDIDATES + "MATCH (l:Learning)-[:HAS_REVISION]->(r) "
            f"WHERE {AUDIENCE_MATCH} AND ($ids IS NULL OR l.id IN $ids) "
            "RETURN l.id AS id, score ORDER BY score DESC, id LIMIT $limit",
            terms=lexical,
            limit=limit,
            ids=eligible_ids,
            parameters=audience.parameters(),
        )
        hits[RetrievalChannel.KEYWORD] = [
            (UUID(row["id"]), row["score"]) for row in await result.data()
        ]
    scope = (
        "UNWIND $ids AS id MATCH (l:Learning {id: id}) "
        if eligible_ids is not None
        else "MATCH (l:Learning {created_by: $personal_creator, audience: 'personal'}) "
    )
    result = await tx.run(
        scope + "MATCH (l)-[:HAS_REVISION]->(r:SearchableRevision) "
        f"WHERE {AUDIENCE_MATCH} AND r.embedding_model = $model "
        "WITH l, vector.similarity.cosine(r.embedding, $vector) AS score WHERE score >= $min_score "
        "RETURN l.id AS id, score ORDER BY score DESC, id LIMIT $limit",
        vector=vector,
        limit=limit,
        model=MODEL,
        ids=eligible_ids,
        min_score=MIN_VECTOR_SCORE,
        parameters=audience.parameters(),
    )
    hits[RetrievalChannel.VECTOR] = [
        (UUID(row["id"]), row["score"]) for row in await result.data()
    ]
    return hits


async def topic_hits(
    tx: AsyncManagedTransaction,
    names: tuple[str, ...],
    limit: int,
    eligible_ids: list[str] | None,
    audience: AudienceFilter,
) -> list[tuple[UUID, float]]:
    topics = await require_topics(tx, list(names))
    result = await tx.run(
        "UNWIND $topics AS id "
        "MATCH (t:Topic {id: id})<-[:ABOUT]-(l:Learning)-[:HAS_REVISION]->(r:SearchableRevision) "
        "WHERE r.number = l.current_revision AND ($ids IS NULL OR l.id IN $ids) "
        f"AND {AUDIENCE_MATCH} "
        "RETURN l.id AS id, count(DISTINCT t) AS score ORDER BY score DESC, id LIMIT $limit",
        topics=[str(topic.id) for topic in topics],
        ids=eligible_ids,
        limit=limit,
        parameters=audience.parameters(),
    )
    return [(UUID(row["id"]), float(row["score"])) for row in await result.data()]


def rank_candidates(
    candidates: Sequence[RecalledLearning],
    rankings: dict[RetrievalChannel, list[tuple[UUID, float]]],
    *,
    explain: bool,
) -> list[RecalledLearning]:
    by_id = {candidate.id: candidate.model_copy(deep=True) for candidate in candidates}
    scores = dict.fromkeys(by_id, 0.0)
    for channel, hits in rankings.items():
        seen: set[UUID] = set()
        rank = 0
        position = 0
        previous_score: float | None = None
        for learning_id, raw_score in hits:
            if learning_id not in by_id or learning_id in seen:
                continue
            seen.add(learning_id)
            position += 1
            # Equally scored matches contribute equally. A database's arbitrary
            # tie order must not override evidence from another retrieval channel.
            if raw_score != previous_score:
                rank = position
            previous_score = raw_score
            scores[learning_id] += 1 / (RANK_FUSION_K + rank)
            if explain:
                by_id[learning_id].retrieval.append(
                    RetrievalMatch(channel=channel, rank=rank, score=raw_score)
                )
    return sorted(by_id.values(), key=lambda item: (-scores[item.id], str(item.id)))


def _scope_score(match: ScopeMatch) -> float:
    if match.kind == ScopeKind.FILE:
        return 3.0
    if match.kind == ScopeKind.REPOSITORY:
        return 1.0
    depth = 0
    for part in PurePosixPath(match.pattern or "").parts:
        if any(char in part for char in "*?["):
            break
        depth += 1
    # Module scores stay between repository and exact-file matches. A longer
    # literal prefix is a useful specificity heuristic, not a glob subset proof.
    return 2.0 + depth / (depth + 1)


def _match_task(
    result: RecallResult, query: str, vector_hits: list[tuple[UUID, float]]
) -> set[str]:
    """Keep task-specific preferences and find files with complementary guidance."""
    strong = {key for key, score in vector_hits if score >= MIN_SCOPED_TASK_SCORE}
    # An exact search phrase or an explicitly named code symbol can also
    # identify the task, including on revisions awaiting an index rebuild.
    literals = [query.strip(), *re.findall(r"`(\w+(?:(?:\.|::)\w+)*)`", query)]
    wording = re.compile(
        r"(?<!\w)(?:" + "|".join(map(re.escape, literals)) + r")(?!\w)", re.I
    )
    relevant = set()
    matched = set()
    for match in result.suppressed:
        if (
            match.relation == LearningRelation.EXCEPTION_TO
            and match.learning.learning_id in strong
        ):
            relevant.add(match.file)
            matched.update(ref.learning_id for ref in match.by)
    for item in result.learnings:
        if item.id in strong or wording.search(
            search_text(
                item.guidance, item.rationale, item.applicability, item.limitation
            )
        ):
            matched.add(item.id)
            relevant.update(match.file for match in item.matches)
    # Shared rules may complement another match on the same file. A personal
    # preference needs its own match, even when it shares a topic or file.
    result.learnings = [
        item
        for item in result.learnings
        if item.audience == Audience.SHARED or item.id in matched
    ]
    result.annotations = [
        item
        for item in result.annotations
        if item.audience == Audience.SHARED or item.learning.learning_id in matched
    ]
    return relevant


def fit_budget(result: RecallResult, request: RecallInput) -> RecallResult:
    candidates = result.learnings
    output = result.model_copy(
        update={
            "suppressed": [],
            "omitted_explanations": len(result.suppressed)
            + result.omitted_explanations,
            "learnings": [],
            "omitted": len(candidates),
            "annotations": [],
            "omitted_annotations": len(result.annotations),
            "conflicts": [],
            "omitted_conflicts": len(result.conflicts),
        },
        deep=True,
    )
    if len(output.context_json()) > request.max_chars:
        raise LearningError(
            "The requested file metadata exceeds max_chars. Increase the budget or request fewer files."
        )
    # Reserve up to half the context (at most MAX_RESERVED_CHARS) for scope
    # assessments and unresolved conflicts, independent of ranking and the limit.
    base_size = len(output.context_json())
    reserved = min(MAX_RESERVED_CHARS, request.max_chars // 2)
    for field, omitted in (
        ("conflicts", "omitted_conflicts"),
        ("annotations", "omitted_annotations"),
    ):
        items = getattr(output, field)
        for item in getattr(result, field):
            items.append(item)
            setattr(output, omitted, getattr(output, omitted) - 1)
            if len(output.context_json()) > min(
                request.max_chars, base_size + reserved
            ):
                items.pop()
                setattr(output, omitted, getattr(output, omitted) + 1)
    for candidate in candidates:
        if len(output.learnings) >= request.limit:
            break
        output.learnings.append(candidate)
        output.omitted -= 1
        if len(output.context_json()) > request.max_chars:
            output.learnings.pop()
            output.omitted += 1
    for explanation in result.suppressed:
        output.suppressed.append(explanation)
        output.omitted_explanations -= 1
        if len(output.context_json()) > request.max_chars:
            output.suppressed.pop()
            output.omitted_explanations += 1
    return output


async def hybrid_recall(
    tx: AsyncManagedTransaction,
    request: RecallInput,
    vector: list[float] | None,
    audience: AudienceFilter,
) -> RecallResult:
    rankings: dict[RetrievalChannel, list[tuple[UUID, float]]] = {}
    result = await graph_recall(tx, request, audience) if request.files else None
    candidate_limit = max(
        MIN_SEARCH_CANDIDATES, request.limit * SEARCH_CANDIDATES_PER_RESULT
    )
    task_files: set[str] | None = None
    if request.query is not None and vector is not None:
        if result is None:
            rankings = await search_hits(
                tx, request.query, vector, candidate_limit, audience
            )
        else:
            eligible = {item.id for item in result.learnings}
            # A query can describe a base rule in a file where an exception
            # overrides it. Use that signal while ranking only eligible rules.
            overridden = {
                match.learning.learning_id
                for match in result.suppressed
                if match.relation == LearningRelation.EXCEPTION_TO
            }
            ids_to_score = sorted(str(key) for key in eligible | overridden)
            hits = await search_hits(
                tx, request.query, vector, len(ids_to_score), audience, ids_to_score
            )
            task_files = _match_task(
                result, request.query, hits.get(RetrievalChannel.VECTOR, [])
            )
            eligible = {item.id for item in result.learnings}
            rankings = {
                channel: [(key, score) for key, score in values if key in eligible][
                    :candidate_limit
                ]
                for channel, values in hits.items()
            }
    if request.topic_names:
        eligible_ids = (
            [str(item.id) for item in result.learnings] if result is not None else None
        )
        rankings[RetrievalChannel.TOPIC] = await topic_hits(
            tx, request.topic_names, candidate_limit, eligible_ids, audience
        )
    if result is not None:
        specificity = {
            item.id: max(_scope_score(match) for match in item.matches)
            for item in result.learnings
        }
        graph_order = sorted(
            result.learnings,
            key=lambda item: (
                -specificity[item.id],
                str(item.id),
            ),
        )
        rankings[RetrievalChannel.GRAPH] = [
            (item.id, specificity[item.id]) for item in graph_order
        ]
    else:
        ids = sorted(
            {str(learning_id) for hits in rankings.values() for learning_id, _ in hits}
        )
        rows = await active_rows(tx, audience=audience, learning_ids=ids) if ids else []
        candidates = [
            RecalledLearning(**active_learning(row).model_dump(), matches=[])
            for row in rows
            if not row["superseded_by"]
        ]
        result = RecallResult(
            files=(), learnings=candidates, suppressed=[], scope_checked=False
        )
        if request.query and audience.personal_creator:
            _match_task(
                result, request.query, rankings.get(RetrievalChannel.VECTOR, [])
            )
    result.learnings = rank_candidates(
        result.learnings, rankings, explain=request.explain
    )
    ids = {str(item.id) for item in result.learnings}
    rows = await (
        await tx.run(
            "MATCH (c:Consolidation {unresolved: true})-[:COMPARES]->(r:SearchableRevision)<-[:HAS_REVISION]-(l:Learning) "
            f"WHERE {AUDIENCE_MATCH} "
            "WITH c, coalesce(l.audience, 'shared') AS audience, collect({id: l.id, guidance: r.guidance}) AS claims WHERE size(claims) = 2 "
            "RETURN c.id AS id, c.inputs AS inputs, c.decision AS decision, claims, audience",
            parameters=audience.parameters(),
        )
    ).data()
    for row in rows:
        claims = {claim["id"]: claim["guidance"] for claim in row["claims"]}
        # File-based recall must establish overlapping scope for both claims.
        if (request.files and not claims.keys() <= ids) or not claims.keys() & ids:
            continue
        if request.files:
            matched_files = [
                {match.file for match in item.matches}
                for item in result.learnings
                if str(item.id) in claims
            ]
            if not set.intersection(*matched_files):
                continue
        inputs = json.loads(row["inputs"])
        result.conflicts.append(
            RecalledConflict(
                audience=row["audience"],
                id=row["id"],
                inputs=inputs,
                reason=json.loads(row["decision"])["reason"],
                guidance=tuple(claims[ref["learning_id"]] for ref in inputs),
            )
        )
    if task_files is not None:
        result.learnings = [
            item
            for item in result.learnings
            if any(m.file in task_files for m in item.matches)
        ]
    return fit_budget(result, request)


async def unindexed_rows(tx: AsyncManagedTransaction) -> list[dict[str, Any]]:
    result = await tx.run(
        "MATCH (l:Learning {status: $active})-[:HAS_REVISION]->(r:LearningRevision) "
        "WHERE r.number = l.current_revision AND NOT EXISTS { (:LearningRevision)-[:SUPERSEDES]->(r) } "
        "RETURN r.id AS id, r.guidance AS guidance, r.rationale AS rationale, "
        "r.applicability AS applicability, r.limitation AS limitation ORDER BY r.id",
        active=LearningStatus.ACTIVE.value,
    )
    return await result.data()


async def save_index_batch(
    tx: AsyncManagedTransaction, rows: list[dict[str, Any]]
) -> int:
    result = await tx.run(
        "UNWIND $rows AS row MATCH (l:Learning {status: $active})-[:HAS_REVISION]->(r:LearningRevision {id: row.id}) "
        "WHERE r.number = l.current_revision AND NOT EXISTS { (:LearningRevision)-[:SUPERSEDES]->(r) } "
        "SET r:SearchableRevision, r.search_text = row.text, r.embedding = row.vector, r.embedding_model = $model "
        "RETURN count(r) AS count",
        rows=rows,
        model=MODEL,
        active=LearningStatus.ACTIVE.value,
    )
    return (await result.single(strict=True))["count"]


def index_batch(rows: list[dict[str, Any]], embedder: Embedder) -> list[dict[str, Any]]:
    texts = [
        search_text(
            row["guidance"],
            row["rationale"],
            row.get("applicability"),
            row.get("limitation"),
        )
        for row in rows
    ]
    vectors = embedder.documents(texts)
    return [
        {"id": row["id"], "text": text, "vector": vector}
        for row, text, vector in zip(rows, texts, vectors, strict=True)
    ]
