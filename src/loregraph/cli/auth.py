"""Manage or serve shared sign-in from the trusted host."""

from pathlib import Path
from typing import Annotated

import typer

from loregraph.auth.config import AuthSettings
from loregraph.auth.store import AuthStore
from loregraph.cli.common import report_errors, require_trusted_host, run_command
from loregraph.cli.review import Assets, explorer_assets
from loregraph.config import Settings
from loregraph.db import Database
from loregraph.learnings.store import LearningStore
from loregraph.projects import ProjectManifest

app = typer.Typer(help="Serve shared sign-in and manage repository invitations.")


def _email(value: str) -> str:
    if "@" not in value or any(character.isspace() for character in value):
        raise typer.BadParameter("Enter a work email address.")
    return value


@app.command()
def invite(email: Annotated[str, typer.Argument(callback=_email)]) -> None:
    """Allow a verified work account to join by email."""
    run_command(lambda db: AuthStore(db).invite(email))
    typer.echo(f"Invited {email}. Send them the account URL for this project.")


@app.command()
def revoke(email: Annotated[str, typer.Argument(callback=_email)]) -> None:
    """Revoke a member's browser sessions and personal tokens."""
    if not run_command(lambda db: AuthStore(db).revoke(email)):
        typer.echo("No invitation matched that email.", err=True)
        raise typer.Exit(1)
    typer.echo(f"Revoked shared access for {email}.")


@app.command()
def serve(
    port: Annotated[int, typer.Option(min=1, max=65535)] = 8000,
    assets: Assets = None,
    projects: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="TOML manifest mapping project names to database environment files.",
        ),
    ] = None,
    host: Annotated[
        str, typer.Option(help="Listen address for the authenticated service.")
    ] = "127.0.0.1",
) -> None:
    """Serve the account page, authenticated MCP, and any built explorer."""
    dist = explorer_assets(assets)
    try:
        import uvicorn

        from loregraph.web import create_project_app, create_web_app
    except ModuleNotFoundError as exc:
        if exc.name not in {"uvicorn", "fastapi", "authlib"}:
            raise
        typer.echo("Install the web server with uv sync --extra web.", err=True)
        raise typer.Exit(1) from None

    with report_errors():
        require_trusted_host()
        config = AuthSettings.load()
        if projects is None:
            app = create_web_app(
                LearningStore(Database(Settings.load())),
                sign_in=config,
                explorer_dist=dist,
            )
        else:
            graphs = {
                name: LearningStore(Database(settings))
                for name, settings in ProjectManifest.load_settings(projects).items()
            }
            app = create_project_app(graphs, sign_in=config, explorer_dist=dist)
    uvicorn.run(app, host=host, port=port, access_log=False, proxy_headers=False)
