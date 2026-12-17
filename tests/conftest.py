"""Run behavior tests against a database owned solely by this pytest session."""

import asyncio
from collections.abc import Callable, Coroutine, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from loregraph.config import Settings
from loregraph.db import Database, initialize_schema
from loregraph.learnings.models import RememberInput
from loregraph.learnings.store import LearningStore
from tooling.neo4j import disposable_neo4j


class TestEmbedder:
    def documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0] + [0.0] * 383 for _ in texts]

    def query(self, text: str) -> list[float]:
        return [1.0] + [0.0] * 383


@pytest.fixture(scope="session")
def database_settings() -> Iterator[Settings]:
    yield from _disposable_database()


@pytest.fixture
def second_database_settings() -> Iterator[Settings]:
    yield from _disposable_database()


def _disposable_database() -> Iterator[Settings]:
    with disposable_neo4j() as graph:
        asyncio.run(initialize_schema(graph.settings))
        yield graph.settings


@pytest.fixture
def run() -> Iterator[Callable[[Coroutine[Any, Any, Any]], Any]]:
    """One event loop per test, so the store's driver serves the whole test."""
    with asyncio.Runner() as runner:
        yield runner.run


@pytest.fixture
def store(
    database_settings: Settings, run: Callable[[Coroutine[Any, Any, Any]], Any]
) -> Iterator[LearningStore]:
    database = Database(database_settings)

    async def clear() -> None:
        async with database.session() as session:
            result = await session.run("MATCH (n) DETACH DELETE n")
            await result.consume()

    run(clear())
    yield LearningStore(database, embedder=TestEmbedder())
    run(database.close())


@pytest.fixture
def submission() -> RememberInput:
    return RememberInput.model_validate_json(
        (Path(__file__).parent / "fixtures" / "learning.json").read_text()
    )
