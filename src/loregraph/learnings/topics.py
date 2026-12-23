"""Define shared topics and attach them to existing learning records."""

from typing import LiteralString
from unicodedata import normalize
from uuid import UUID, uuid4

from neo4j import AsyncManagedTransaction

from loregraph.actors import Actor, record_actor
from loregraph.db import Database
from loregraph.errors import LearningConflict, LearningNotFound
from loregraph.learnings.audience import require_owner
from loregraph.learnings.models import Audience, Topic, TopicAssignment, TopicInput

TOPIC_PROJECTION: LiteralString = """COLLECT {
    MATCH (l)-[:ABOUT]->(t:Topic)
    RETURN t {.id, .name, .description} AS topic ORDER BY t.key
}"""


def topic_key(name: str) -> str:
    return " ".join(normalize("NFKC", name).casefold().split())


async def _add_topic(tx: AsyncManagedTransaction, request: TopicInput) -> Topic:
    result = await tx.run(
        "MERGE (t:Topic {key: $key}) "
        "ON CREATE SET t.id = $id, t.name = $name, t.description = $description "
        "RETURN t {.id, .name, .description} AS topic",
        key=topic_key(request.name),
        id=str(uuid4()),
        **request.model_dump(),
    )
    row = await result.single(strict=True)
    return Topic.model_validate(row["topic"])


async def _topics(
    tx: AsyncManagedTransaction, names: list[str] | None = None
) -> list[Topic]:
    result = await tx.run(
        "MATCH (t:Topic) WHERE $names IS NULL OR t.name IN $names "
        "RETURN t {.id, .name, .description} AS topic ORDER BY t.key",
        names=names,
    )
    return [Topic.model_validate(row["topic"]) for row in await result.data()]


async def require_topics(tx: AsyncManagedTransaction, names: list[str]) -> list[Topic]:
    topics = await _topics(tx, names)
    if missing := sorted(set(names) - {topic.name for topic in topics}):
        raise LearningNotFound(
            f"Unknown topics: {', '.join(missing)}. List topics and try again."
        )
    return topics


async def update_topics(
    tx: AsyncManagedTransaction,
    learning_id: str,
    request: TopicAssignment,
    *,
    actor: Actor | None,
) -> list[Topic]:
    """Update metadata while the caller holds the learning's write lock."""
    result = await tx.run(
        "MATCH (l:Learning {id: $id}) "
        "RETURN [(l)-[:ABOUT]->(t:Topic) | t.name] AS topic_names, "
        "l.audience AS audience, l.created_by AS creator",
        id=learning_id,
    )
    row = await result.single(strict=True)
    if row["audience"] == Audience.PERSONAL:
        require_owner(Audience.PERSONAL, UUID(row["creator"]), actor)
        await record_actor(tx, actor)
    current = set(row["topic_names"])
    desired = set(request.topic_names)
    expected = set(request.expected_topic_names)
    if current != desired and current != expected:
        raise LearningConflict(
            "These topics changed. Reload the learning and try again."
        )

    topics = [
        topic
        for topic in await require_topics(tx, sorted(desired | expected))
        if topic.name in desired
    ]
    if current == desired:
        return topics

    result = await tx.run(
        """
        MATCH (l:Learning {id: $id})
        OPTIONAL MATCH (l)-[old:ABOUT]->(t:Topic)
        WHERE t.name IN $removed
        DELETE old
        WITH DISTINCT l
        UNWIND $added AS topic_id
        MATCH (t:Topic {id: topic_id})
        MERGE (l)-[:ABOUT]->(t)
        """,
        id=learning_id,
        removed=sorted(current - desired),
        added=[str(topic.id) for topic in topics if topic.name not in current],
    )
    await result.consume()
    return topics


class TopicStore:
    def __init__(self, database: Database):
        self.database = database

    async def add(self, request: TopicInput) -> Topic:
        async with self.database.session() as session:
            return await session.execute_write(_add_topic, request)

    async def catalog(self) -> list[Topic]:
        async with self.database.session() as session:
            return await session.execute_read(_topics)
