"""Local semantic embeddings; no conversation text is sent to a hosted service."""

import asyncio
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from loregraph.errors import LearningError

MODEL = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384


class Embedder(Protocol):
    def documents(self, texts: Sequence[str]) -> list[list[float]]: ...
    def query(self, text: str) -> list[float]: ...


@lru_cache(maxsize=2)
def _model(cache_dir: str):
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=MODEL, cache_dir=cache_dir, threads=1)


class LocalEmbedder:
    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = str(cache_dir.absolute())

    def documents(self, texts: Sequence[str]) -> list[list[float]]:
        try:
            return [
                vector.tolist()
                for vector in _model(self.cache_dir).passage_embed(list(texts))
            ]
        except (ValueError, OSError, RuntimeError) as exc:
            raise LearningError(
                "Local embedding failed. Check the model cache and first-run download access."
            ) from exc

    def query(self, text: str) -> list[float]:
        try:
            return next(_model(self.cache_dir).query_embed(text)).tolist()
        except (ValueError, OSError, RuntimeError) as exc:
            raise LearningError(
                "Local query embedding failed. Check the model cache and first-run download access."
            ) from exc


def search_text(
    guidance: str,
    rationale: str | None,
    applicability: str | None = None,
    limitation: str | None = None,
) -> str:
    return "\n".join(
        part for part in (guidance, applicability, rationale, limitation) if part
    )


# Inference is CPU-bound, so it runs in a worker thread to keep the event loop
# responsive. These threads only embed text; they never touch the database.
async def embed_documents(
    embedder: Embedder, texts: Sequence[str]
) -> list[list[float]]:
    return await asyncio.to_thread(embedder.documents, list(texts))


async def embed_query(embedder: Embedder, text: str) -> list[float]:
    return await asyncio.to_thread(embedder.query, text)
