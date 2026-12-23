"""Manage a multi-project service from its trusted host."""

import asyncio
import json
import os
import shlex
from pathlib import Path
from typing import Annotated

import typer

from loregraph.auth.store import AuthStore
from loregraph.cli.auth import Email
from loregraph.cli.common import report_errors, require_trusted_host
from loregraph.db import Database
from loregraph.errors import LearningError
from loregraph.project_admin import create_project
from loregraph.projects import ProjectManifest, project_settings

app = typer.Typer(help="Manage separate repository graphs on one host.")
Projects = Annotated[
    Path,
    typer.Option(
        dir_okay=False, help="Manifest used by loregraph auth serve --projects."
    ),
]
DEFAULT_PROJECTS = Path(".local/projects.toml")


@app.callback()
def check_host() -> None:
    with report_errors():
        require_trusted_host()


def _check_environment(env_file: Path | None) -> None:
    if env_file is not None:
        require_trusted_host(env_file)
    if any(key.upper().startswith("LOREGRAPH_NEO4J_") for key in os.environ):
        raise LearningError(
            "Unset LOREGRAPH_NEO4J_* in the host environment. "
            "Database settings must come from each project's environment file."
        )


@app.command()
def create(
    name: str,
    projects: Projects = DEFAULT_PROJECTS,
    env_file: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="Use an existing Neo4j environment file instead of starting Docker.",
        ),
    ] = None,
) -> None:
    """Start a dedicated Neo4j database, initialize the schema and register a project."""
    with report_errors():
        _check_environment(env_file)
        try:
            file = create_project(projects, name, env_file)
        except OSError as exc:
            raise LearningError(f"Could not configure {name}: {exc}") from exc
    typer.echo(f"Created {name}. MCP: /projects/{name}/mcp/")
    typer.echo(f"Register the sign-in callback /projects/{name}/auth/callback.")
    typer.echo(
        f"Start or restart: loregraph auth serve --projects {shlex.quote(str(projects))}"
    )
    prefix = f"LOREGRAPH_ENV_FILE={shlex.quote(str(file.absolute()))}"
    typer.echo(
        f"Optional workers:\n  {prefix} loregraph worker\n  {prefix} loregraph consolidation worker"
    )


@app.command("list")
def list_projects(projects: Projects = DEFAULT_PROJECTS) -> None:
    """List configured projects and their MCP paths without opening any databases."""
    with report_errors():
        names = (
            []
            if projects == DEFAULT_PROJECTS and not projects.exists()
            else sorted(ProjectManifest.files(projects))
        )
    typer.echo(
        json.dumps(
            [{"name": name, "mcp": f"/projects/{name}/mcp/"} for name in names],
            indent=2,
        )
    )


@app.command()
def invite(name: str, email: Email, projects: Projects = DEFAULT_PROJECTS) -> None:
    """Allow a verified work account to join this project."""

    async def add_member(file: Path) -> None:
        async with Database(project_settings(name, file)) as database:
            await AuthStore(database).invite(email)

    with report_errors():
        file = ProjectManifest.files(projects).get(name)
        if file is None:
            raise LearningError(f"Unknown project: {name}.")
        _check_environment(file)
        asyncio.run(add_member(file))
    typer.echo(f"Invited {email} to {name}. Send them /projects/{name}/auth.")
