"""Start a disposable local Neo4j instance for tests and measurements."""

import json
import subprocess
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex
from uuid import uuid4

from pydantic import SecretStr

from loregraph.config import Settings

# Keep the database version and memory limits in step with compose.yaml.
IMAGE = "neo4j:2026.10.2"


@dataclass(frozen=True)
class DisposableNeo4j:
    settings: Settings
    image: str
    image_id: str


def _docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    ).stdout.strip()


@contextmanager
def disposable_neo4j(
    *, embedding_cache: Path | None = None
) -> Generator[DisposableNeo4j]:
    name = f"loregraph-disposable-{uuid4().hex}"
    password = token_hex(20)
    _docker(
        "run",
        "--rm",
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
        IMAGE,
    )
    try:
        deadline = time.monotonic() + 120
        while (
            _docker("inspect", "--format", "{{.State.Health.Status}}", name)
            != "healthy"
        ):
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"Disposable Neo4j did not start:\n{_docker('logs', name)}"
                )
            time.sleep(1)
        info = json.loads(_docker("inspect", name))[0]
        port = info["NetworkSettings"]["Ports"]["7687/tcp"][0]["HostPort"]
        settings = Settings(
            _env_file=None,
            neo4j_uri=f"bolt://127.0.0.1:{port}",
            neo4j_username="neo4j",
            neo4j_password=SecretStr(password),
            neo4j_database="neo4j",
            embedding_cache=embedding_cache or Path(".local/models"),
        )
        yield DisposableNeo4j(settings, IMAGE, info["Image"])
    finally:
        _docker("stop", "-t", "5", name)
