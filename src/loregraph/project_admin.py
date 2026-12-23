"""Provision one repository database and publish its project on the trusted host."""

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
from contextlib import ExitStack
from pathlib import Path
from secrets import token_hex

from loregraph.config import Settings
from loregraph.db import Database, initialize_schema
from loregraph.errors import LearningError
from loregraph.projects import PROJECT_NAME, ProjectManifest
from loregraph.resources import COMPOSE_FILE


def _new_database(name: str, env_file: Path, rollback: ExitStack) -> None:
    # Keep both ports reserved until we have selected distinct loopback ports.
    with socket.socket() as bolt, socket.socket() as http:
        bolt.bind(("127.0.0.1", 0))
        http.bind(("127.0.0.1", 0))
        bolt_port = bolt.getsockname()[1]
        http_port = http.getsockname()[1]

    # A new Compose project owns its volume even if another host manifest uses this name.
    project = f"loregraph-{name}-{token_hex(8)}"
    try:
        fd = os.open(env_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise LearningError(
            f"Refusing to overwrite {env_file}. Use --env-file to register an existing database."
        ) from None
    rollback.callback(env_file.unlink)
    with os.fdopen(fd, "w") as file:
        file.write(
            f"COMPOSE_PROJECT_NAME={project}\n"
            f"LOREGRAPH_BOLT_PORT={bolt_port}\n"
            f"LOREGRAPH_HTTP_PORT={http_port}\n"
            "LOREGRAPH_NEO4J_RESTART=unless-stopped\n"
            f"LOREGRAPH_NEO4J_URI=bolt://127.0.0.1:{bolt_port}\n"
            "LOREGRAPH_NEO4J_USERNAME=neo4j\n"
            "LOREGRAPH_NEO4J_DATABASE=neo4j\n"
            f"LOREGRAPH_NEO4J_PASSWORD={token_hex(24)}\n"
        )

    docker = shutil.which("docker")
    if docker is None:
        raise LearningError("Install Docker with Compose and start Docker.")

    command = [docker, "compose", "-f", str(COMPOSE_FILE), "-p", project]
    command.extend(["--env-file", str(env_file)])
    env = os.environ.copy()
    env.pop("LOREGRAPH_BOLT_PORT", None)
    env.pop("LOREGRAPH_HTTP_PORT", None)
    rollback.callback(
        subprocess.run, [*command, "down", "--volumes"], env=env, capture_output=True
    )
    result = subprocess.run(
        [*command, "up", "-d", "--wait", "--wait-timeout", "120", "neo4j"],
        env=env,
        capture_output=True,
    )
    if result.returncode:
        raise LearningError(
            f"Could not start Neo4j for {name}. Check Docker Compose and the Docker daemon."
        )


async def _initialize(name: str, settings: dict[str, Settings]) -> None:
    owners = {}
    for project, config in settings.items():
        async with Database(config, require_schema=False) as database:
            identity = await database.identity()
            if identity in owners:
                raise LearningError(
                    f"Project {owners[identity]} already uses this Neo4j database."
                )
            owners[identity] = project
    await initialize_schema(settings[name])


def create_project(path: Path, name: str, env_file: Path | None) -> Path:
    if not re.fullmatch(PROJECT_NAME, name):
        raise LearningError("Use lowercase letters, digits and hyphens between words.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    pending = path.with_name(f".{path.name}.pending")
    with ExitStack() as rollback:
        # Exclusive creation serializes CLI writers. Readers see only the last ready manifest.
        try:
            pending.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            raise LearningError(
                f"Another project update is pending at {pending}."
            ) from None
        rollback.callback(pending.unlink)
        contents = "[projects]"
        if path.exists():
            if name in ProjectManifest.files(path):
                raise LearningError(f"Project {name} already exists.")
            contents = path.read_text(encoding="utf-8").rstrip("\n")
        target = env_file or path.parent / f"{name}.env"
        if target.resolve() == path.resolve():
            raise LearningError(
                "Use separate paths for the manifest and environment file."
            )
        relative = os.path.relpath(target, path.parent)
        pending.write_text(
            f"{contents}\n{name} = {json.dumps(relative, ensure_ascii=False)}\n",
            encoding="utf-8",
        )
        if env_file is None:
            _new_database(name, target, rollback)
        settings = ProjectManifest.load_settings(pending)
        asyncio.run(_initialize(name, settings))
        pending.replace(path)
        rollback.pop_all()
    return target
