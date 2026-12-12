"""Serve the learning explorer and its review queue."""

from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from loregraph.auth.config import RemoteSettings
from loregraph.config import Settings
from loregraph.db import Database
from loregraph.learnings.store import LearningStore
from loregraph.resources import EXPLORER_DIST

app = typer.Typer()
Assets = Annotated[Path | None, typer.Option(help="Path to the built React explorer.")]
WEB_INSTALL_HINT = "Install the wheel with the web extra, or run `uv sync --extra web` in the source checkout."


def explorer_assets(path: Path | None, *, required: bool = False) -> Path | None:
    dist = path or EXPLORER_DIST
    if (dist / "index.html").is_file() and (dist / "assets").is_dir():
        return dist
    if required or path is not None:
        raise typer.BadParameter(
            f"No explorer build at {dist}. Select a directory containing index.html and assets, "
            "or run `make explorer` from the source checkout.",
            param_hint="--assets",
        )
    return None


@app.command("review")
@app.command()
def explorer(
    env_file: Annotated[Path | None, typer.Option(exists=True, dir_okay=False)] = None,
    port: Annotated[int, typer.Option(min=1, max=65535)] = 8502,
    assets: Assets = None,
) -> None:
    """Browse learnings, follow connections, and review changes on loopback."""
    dist = explorer_assets(assets, required=True)
    try:
        import uvicorn

        from loregraph.web import create_web_app
    except ModuleNotFoundError as exc:
        if exc.name not in {"uvicorn", "fastapi", "authlib"}:
            raise
        typer.echo(WEB_INSTALL_HINT, err=True)
        raise typer.Exit(1) from None

    try:
        if RemoteSettings.load(env_file).shared_url:
            typer.echo("Open the shared LoreGraph URL in your browser.", err=True)
            raise typer.Exit(1)
        settings = Settings.load(env_file)
    except ValidationError:
        typer.echo(
            "Check the LoreGraph configuration in your environment file.", err=True
        )
        raise typer.Exit(1) from None

    application = create_web_app(
        LearningStore(Database(settings)), port=port, explorer_dist=dist
    )
    uvicorn.run(
        application, host="127.0.0.1", port=port, access_log=False, proxy_headers=False
    )
