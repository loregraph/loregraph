"""Failures callers can resolve by correcting a request or inspecting its target."""

from neo4j.exceptions import (
    AuthError,
    ConfigurationError,
    Neo4jError,
    ServiceUnavailable,
    SessionExpired,
)


class LearningError(Exception):
    """An operation cannot be applied to the requested learning or scope."""


class ProviderError(LearningError):
    """An operator-facing analysis failure safe to store and print."""


class LearningNotFound(LearningError):
    pass


class LearningConflict(LearningError):
    pass


class LearningForbidden(LearningError):
    pass


class SchemaError(Exception):
    """The database does not have the schema LoreGraph expects."""


def failure_message(exc: BaseException) -> str | None:
    """Explain a failure the user can act on; None means an unexpected error."""
    match exc:
        case LearningError():
            return str(exc)
        case SchemaError():
            return (
                f"{exc}\nRun `loregraph schema init` to create missing constraints. "
                "Existing constraints with a different definition need manual review."
            )
        case AuthError():
            return "Neo4j authentication failed. Check the username and password."
        case ServiceUnavailable() | SessionExpired():
            return (
                "Cannot connect to Neo4j. Check LOREGRAPH_NEO4J_URI and run "
                "`docker compose up -d --wait` for the local database."
            )
        case ConfigurationError():
            return "Invalid Neo4j connection settings. Check LOREGRAPH_NEO4J_URI."
        case Neo4jError():
            return (
                f"Neo4j rejected the operation ({exc.code}). "
                "Check the database name, permissions, and database logs."
            )
    return None
