"""Shared argument types and error reporting for CLI commands."""

import asyncio
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer
from pydantic import ValidationError

from loregraph.auth.config import RemoteSettings
from loregraph.config import Settings
from loregraph.db import Database
from loregraph.errors import LearningError, failure_message
from loregraph.learnings.models import LearningRef
from loregraph.operations import Operations, open_operations
from loregraph.paths import relative_path

ScopeFiles = Annotated[
    list[str] | None,
    typer.Option("--file", help="Apply to this file; repeat for more files."),
]
ScopeModules = Annotated[
    list[str] | None,
    typer.Option("--module", help="Apply to this named module; repeat as needed."),
]
EvidenceFiles = Annotated[
    list[str] | None,
    typer.Option("--evidence-file", help="File referenced by the original evidence."),
]
ExceptionTargets = Annotated[
    list[str] | None,
    typer.Option("--exception-to", help="Scoped exception to LEARNING_ID@REVISION."),
]
SupersededTargets = Annotated[
    list[str] | None,
    typer.Option("--supersedes", help="Permanently replace LEARNING_ID@REVISION."),
]
RepositoryRoot = Annotated[
    Path | None,
    typer.Option(
        "--repo-root",
        file_okay=False,
        exists=True,
        help="Root used to convert absolute paths; defaults to the current Git worktree.",
    ),
]
JsonFile = Annotated[Path, typer.Argument(exists=True, dir_okay=False)]


def repository_paths(values: list[str] | None, root: Path | None) -> tuple[str, ...]:
    try:
        return tuple(relative_path(value, root) for value in values or ())
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None


def learning_refs(values: list[str] | None) -> tuple[LearningRef, ...]:
    refs = []
    for value in values or ():
        try:
            learning_id, number = value.rsplit("@", 1)
            refs.append(
                LearningRef(learning_id=UUID(learning_id), revision=int(number))
            )
        except ValueError:
            raise typer.BadParameter(
                "Use LEARNING_ID@REVISION for each relationship target."
            ) from None
    return tuple(refs)


def run_operations[T](operation: Callable[[Operations], Awaitable[T]]) -> T:
    async def run() -> T:
        async with open_operations() as operations:
            return await operation(operations)

    with report_errors():
        return asyncio.run(run())


def require_trusted_host(env_file: Path | None = None) -> None:
    if RemoteSettings.load(env_file).shared_url is not None:
        raise LearningError(
            "Run this maintenance command on the trusted LoreGraph host."
        )


def run_command[T](operation: Callable[[Database], Awaitable[T]]) -> T:
    """Run a trusted-host operation with one database driver."""

    async def with_database() -> T:
        require_trusted_host()
        async with Database(Settings.load()) as database:
            return await operation(database)

    with report_errors():
        return asyncio.run(with_database())


def run_setup[T](operation: Callable[[Settings], Awaitable[T]]) -> T:
    """Run a command that manages its own connection, such as schema setup."""

    async def with_settings() -> T:
        require_trusted_host()
        return await operation(Settings.load())

    with report_errors():
        return asyncio.run(with_settings())


@contextmanager
def report_errors() -> Generator[None]:
    try:
        yield
    except ValidationError as exc:
        typer.echo(
            "Invalid input or configuration. Check the fields below and .env.", err=True
        )
        for error in exc.errors(include_input=False, include_url=False):
            field = ".".join(str(part) for part in error["loc"])
            typer.echo(f"  {field}: {error['msg']}", err=True)
        raise typer.Exit(1) from None
    except Exception as exc:
        message = failure_message(exc)
        if message is None:
            raise
        typer.echo(message, err=True)
        raise typer.Exit(1) from None
