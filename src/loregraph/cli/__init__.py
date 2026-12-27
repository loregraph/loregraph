"""Command-line entry point; database behavior lives outside the CLI."""

import typer

from loregraph.cli import (
    agents,
    auth,
    codex,
    consolidation,
    database,
    learnings,
    modules,
    projects,
    proposals,
    review,
    topics,
)
from loregraph.resources import SKILLS_DIR

app = typer.Typer(help="Store and recall coding guidance for one repository.")
app.command("setup-agent")(agents.setup_agent)
app.add_typer(auth.app, name="auth")
app.add_typer(review.app)
app.add_typer(database.app)
app.add_typer(learnings.app)
app.add_typer(modules.app, name="module")
app.add_typer(projects.app, name="project")
app.add_typer(topics.app, name="topic")
app.add_typer(consolidation.app, name="consolidation")
app.add_typer(proposals.app)
app.add_typer(codex.app)


@app.command("skills-path")
def skills_path() -> None:
    """Print the directory containing the LoreGraph agent skills."""
    typer.echo(str(SKILLS_DIR))
