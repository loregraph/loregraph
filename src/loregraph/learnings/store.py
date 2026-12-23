"""Entry point for saving, inspecting, and recalling explicit guidance."""

import asyncio
from datetime import UTC, datetime
from uuid import UUID

from loregraph.actors import Actor
from loregraph.db import Database
from loregraph.embeddings import (
    Embedder,
    LocalEmbedder,
    embed_documents,
    embed_query,
    search_text,
)
from loregraph.learnings.annotations import refresh_target_annotations
from loregraph.learnings.audience import AudienceFilter
from loregraph.learnings.models import (
    ActiveLearning,
    Audience,
    Learning,
    RecalledAnnotation,
    RecallInput,
    RecallResult,
    RememberInput,
    RetireInput,
    ReviseInput,
    Topic,
    TopicAssignment,
)
from loregraph.learnings.recall import recall as scoped_recall
from loregraph.learnings.search import (
    hybrid_recall,
    index_batch,
    save_index_batch,
    unindexed_rows,
)
from loregraph.learnings.transactions import (
    assign_topics,
    list_active_learnings,
    read_learning,
    remember_learning,
    retire_learning,
    revise_learning,
)

INDEX_BATCH_SIZE = 32


class LearningStore:
    def __init__(self, database: Database, embedder: Embedder | None = None) -> None:
        self.database = database
        self.embedder = embedder or LocalEmbedder(database.settings.embedding_cache)

    async def remember(
        self, request: RememberInput, *, actor: Actor | None
    ) -> Learning:
        embedding = (
            await embed_documents(
                self.embedder,
                [
                    search_text(
                        request.guidance,
                        request.rationale,
                        request.applicability,
                        request.limitation,
                    )
                ],
            )
        )[0]
        async with self.database.session() as session:
            return await session.execute_write(
                remember_learning,
                request,
                datetime.now(UTC),
                embedding,
                actor=actor,
                created_by=actor.id if actor is not None else None,
            )

    async def inspect(self, learning_id: UUID) -> Learning:
        async with self.database.session() as session:
            return await session.execute_read(read_learning, str(learning_id))

    async def assign_topics(
        self, learning_id: UUID, request: TopicAssignment, *, actor: Actor | None = None
    ) -> list[Topic]:
        async with self.database.session() as session:
            return await session.execute_write(
                assign_topics, str(learning_id), request, actor
            )

    async def revise(
        self, learning_id: UUID, request: ReviseInput, *, actor: Actor | None
    ) -> Learning:
        embedding = (
            await embed_documents(
                self.embedder,
                [
                    search_text(
                        request.guidance,
                        request.rationale,
                        request.applicability,
                        request.limitation,
                    )
                ],
            )
        )[0]
        async with self.database.session() as session:
            return await session.execute_write(
                revise_learning,
                str(learning_id),
                request,
                datetime.now(UTC),
                embedding,
                actor=actor,
            )

    async def retire(
        self, learning_id: UUID, request: RetireInput, *, actor: Actor | None
    ) -> Learning:
        async with self.database.session() as session:
            return await session.execute_write(
                retire_learning,
                str(learning_id),
                request,
                datetime.now(UTC),
                actor=actor,
            )

    async def list_active(
        self,
        *,
        actor_id: UUID | None = None,
        audience: Audience | None = None,
        creator: UUID | None = None,
    ) -> list[ActiveLearning]:
        async with self.database.session() as session:
            return await session.execute_read(
                list_active_learnings,
                AudienceFilter.for_query(actor_id, audience, creator),
            )

    async def annotations(
        self,
        files: tuple[str, ...],
        *,
        actor_id: UUID | None = None,
        audience: Audience | None = None,
        creator: UUID | None = None,
    ) -> list[RecalledAnnotation]:
        request = RecallInput(files=files)
        async with self.database.session() as session:
            result = await session.execute_read(
                scoped_recall,
                request,
                AudienceFilter.for_query(actor_id, audience, creator),
            )
            return result.annotations

    async def recall(
        self, request: RecallInput, *, actor_id: UUID | None = None
    ) -> RecallResult:
        audience = AudienceFilter.for_query(actor_id, request.audience, request.creator)
        vector = (
            await embed_query(self.embedder, request.query) if request.query else None
        )
        async with self.database.session() as session:
            return await session.execute_read(hybrid_recall, request, vector, audience)

    async def rebuild_index(self) -> int:
        async with self.database.session() as session:
            rows = await session.execute_read(unindexed_rows)
        count = 0
        for start in range(0, len(rows), INDEX_BATCH_SIZE):
            batch = await asyncio.to_thread(
                index_batch, rows[start : start + INDEX_BATCH_SIZE], self.embedder
            )
            async with self.database.session() as session:
                count += await session.execute_write(save_index_batch, batch)
        async with self.database.session() as session:
            await session.execute_write(refresh_target_annotations)
        return count
