"""Run behavior tests against a database owned solely by this pytest session."""

import asyncio
import json
import subprocess
import time
from collections.abc import Callable, Coroutine, Iterator, Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from pydantic import SecretStr

from loregraph.config import Settings
from loregraph.db import Database, initialize_schema
from loregraph.learnings.models import RememberInput
from loregraph.learnings.store import LearningStore


class TestEmbedder:
    def documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0] + [0.0] * 383 for _ in texts]

    def query(self, text: str) -> list[float]:
        return [1.0] + [0.0] * 383


def _docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture(scope="session")
def database_settings() -> Iterator[Settings]:
    yield from _disposable_database()


@pytest.fixture
def second_database_settings() -> Iterator[Settings]:
    yield from _disposable_database()


def _disposable_database() -> Iterator[Settings]:
    name = f"loregraph-pytest-{uuid4().hex}"
    password = "loregraph-disposable-test"
    # Match Compose's image, memory budget, and HTTP readiness probe, but never
    # attach development data. Schema checks verify authenticated Bolt access.
    _docker(
        "run",
        "--detach",
        "--name",
        name,
        "--publish",
        "127.0.0.1::7687",
        "--env",
        f"NEO4J_AUTH=neo4j/{password}",
        "--env",
        "NEO4J_server_memory_heap_initial__size=256m",
        "--env",
        "NEO4J_server_memory_heap_max__size=512m",
        "--env",
        "NEO4J_server_memory_pagecache_size=256m",
        "--health-cmd",
        "wget --spider --quiet --timeout=4 http://localhost:7474",
        "--health-interval",
        "2s",
        "--health-timeout",
        "5s",
        "--health-start-period",
        "10s",
        "--health-retries",
        "40",
        "neo4j:2026.10.2",
    )
    try:
        deadline = time.monotonic() + 120
        while (
            _docker("inspect", "--format", "{{.State.Health.Status}}", name)
            != "healthy"
        ):
            if time.monotonic() >= deadline:
                pytest.fail(f"Test Neo4j did not start:\n{_docker('logs', name)}")
            time.sleep(1)
        ports = json.loads(
            _docker("inspect", "--format", "{{json .NetworkSettings.Ports}}", name)
        )
        port = ports["7687/tcp"][0]["HostPort"]
        settings = Settings(
            _env_file=None,
            neo4j_uri=f"bolt://127.0.0.1:{port}",
            neo4j_username="neo4j",
            neo4j_password=SecretStr(password),
            neo4j_database="neo4j",
        )
        asyncio.run(initialize_schema(settings))
        yield settings
    finally:
        _docker("rm", "--force", "--volumes", name)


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
