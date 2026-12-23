"""Provision isolated graphs and manage access through the trusted-host CLI."""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from loregraph.auth.store import AuthStore
from loregraph.cli import app
from loregraph.db import Database
from loregraph.projects import ProjectManifest
from loregraph.resources import COMPOSE_FILE


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for key in list(os.environ):
        if key.startswith(("LOREGRAPH_", "COMPOSE_")):
            monkeypatch.delenv(key)
    runner = CliRunner()

    def project(*args: str):
        return runner.invoke(app, ["project", *args], catch_exceptions=False)

    return project


def test_create_list_and_invite_only_one_project(cli, store, run):
    assert json.loads(cli("list").output) == []
    settings = store.database.settings
    password = settings.neo4j_password.get_secret_value()
    Path("existing.env").write_text(
        f"LOREGRAPH_NEO4J_URI={settings.neo4j_uri}\n"
        f"LOREGRAPH_NEO4J_PASSWORD={password}\n"
    )
    manifest = Path(".local/projects.toml")
    existing = cli("create", "platform", "--env-file", "existing.env")
    assert existing.exit_code == 0, existing.output
    assert password not in existing.output
    assert (
        ProjectManifest.load_settings(manifest)["platform"].neo4j_uri
        == settings.neo4j_uri
    )

    original = manifest.read_bytes()
    alias = cli("create", "alias", "--env-file", "existing.env")
    assert alias.exit_code == 1 and "already uses" in alias.output
    assert manifest.read_bytes() == original

    created = cli("create", "billing")
    assert created.exit_code == 0, created.output
    env = Path(".local/billing.env")
    project = re.search(
        r"^COMPOSE_PROJECT_NAME=(loregraph-billing-[a-f0-9]+)$", env.read_text(), re.M
    )
    assert project
    try:
        assert env.stat().st_mode & 0o077 == 0
        graphs = ProjectManifest.load_settings(manifest)
        assert graphs["billing"].neo4j_password.get_secret_value() not in created.output
        assert json.loads(cli("list").output) == [
            {"name": "billing", "mcp": "/projects/billing/mcp/"},
            {"name": "platform", "mcp": "/projects/platform/mcp/"},
        ]
        email = "ana@example.test"
        assert cli("invite", "billing", email).exit_code == 0
        assert cli("invite", "unknown", email).exit_code == 1

        async def verify():
            async with Database(graphs["billing"]) as database:
                assert await AuthStore(database).identify("ana", email, "Ana")
            assert await AuthStore(store.database).identify("ana", email, "Ana") is None

        run(verify())
    finally:
        subprocess.run(
            [
                "docker",
                "compose",
                "-p",
                project[1],
                "-f",
                COMPOSE_FILE,
                "--env-file",
                env,
                "down",
                "--volumes",
            ],
            check=True,
        )


def test_failed_creation_preserves_host_files(cli, monkeypatch):
    manifest = Path("projects.toml")
    original = '[projects]\nplatform = "platform.env"\n'
    manifest.write_text(original)
    Path("platform.env").write_text("LOREGRAPH_NEO4J_PASSWORD=private\n")
    monkeypatch.setenv("PATH", "")
    for name, message in [
        ("platform", "already exists"),
        ("../escape", "lowercase letters"),
        ("billing", "Install Docker"),
    ]:
        result = cli("create", name, "--projects", str(manifest))
        assert result.exit_code == 1 and message in result.output
        assert "private" not in result.output
    assert manifest.read_text() == original
    assert Path("platform.env").read_text() == "LOREGRAPH_NEO4J_PASSWORD=private\n"
    assert not Path("billing.env").exists()
    assert not Path(".projects.toml.pending").exists()

    monkeypatch.setenv("LOREGRAPH_NEO4J_URI", "bolt://wrong-database")
    result = cli("invite", "platform", "ana@example.test", "--projects", str(manifest))
    assert result.exit_code == 1 and "Unset LOREGRAPH_NEO4J_" in result.output
