"""Build bounded evidence and guidance context before proposing a learning."""

from loregraph.db import Database
from loregraph.embeddings import Embedder
from loregraph.learnings.models import Evidence, LearningRef, RecallInput
from loregraph.learnings.search import fulltext_terms
from loregraph.learnings.store import LearningStore
from loregraph.learnings.transactions import read_evidence
from loregraph.proposals.models import SynthesisContext, SynthesisLearning

MAX_CONTEXT_CHARS = 40000
MAX_QUERY_CHARS = 12000


async def synthesis_context(
    database: Database, embedder: Embedder, evidence: Evidence
) -> SynthesisContext:
    graph = LearningStore(database, embedder)
    # Search meaning across scopes: the correction may be another application of
    # a rule currently restricted to a different file. Broadening still needs review.
    query = "\n".join([evidence.text, *(c.text for c in evidence.context)])[
        :MAX_QUERY_CHARS
    ]
    semantic = await graph.recall(RecallInput(query=query, limit=6, max_chars=14000))
    candidates = {item.id: item for item in semantic.learnings}
    if evidence.files:
        scoped = await graph.recall(
            RecallInput(files=evidence.files, limit=4, max_chars=10000)
        )
        for item in scoped.learnings:
            candidates.setdefault(item.id, item)
    context = SynthesisContext()
    for item in list(candidates.values())[:8]:
        learning = await graph.inspect(item.id)
        candidate = SynthesisLearning(
            target=LearningRef(
                learning_id=learning.id, revision=learning.current_revision
            ),
            content=learning.revisions[-1],
        )
        context.learnings.append(candidate)
        if len(context.model_dump_json()) > MAX_CONTEXT_CHARS:
            context.learnings.pop()

    terms = fulltext_terms(evidence.text)
    source_ids: list[str] = []
    async with database.session() as session:
        if terms:
            result = await session.run(
                "MATCH (e:Evidence) "
                "SEARCH e IN (FULLTEXT INDEX loregraph_evidence_text FOR $terms LIMIT 16) SCORE AS score "
                "WHERE e.id <> $id RETURN e.source_id AS source_id ORDER BY score DESC, e.source_id",
                terms=terms,
                id=str(evidence.id),
            )
            source_ids.extend(row["source_id"] for row in await result.data())
        result = await session.run(
            "MATCH (e:Evidence)-[:REFERENCES]->(f:File) "
            "WHERE f.id IN $files AND e.id <> $id "
            "RETURN DISTINCT e.source_id AS source_id, e.created_at AS created_at "
            "ORDER BY created_at DESC, source_id LIMIT 8",
            files=list(evidence.files),
            id=str(evidence.id),
        )
        source_ids.extend(row["source_id"] for row in await result.data())
        included = {
            c.evidence.source_id
            for item in context.learnings
            for c in item.content.citations
        }
        for source_id in dict.fromkeys(source_ids):
            if source_id in included:
                continue
            item = await session.execute_read(read_evidence, source_id)
            context.evidence.append(item)
            if len(context.model_dump_json()) > MAX_CONTEXT_CHARS:
                context.evidence.pop()
    return context
