"""Connection and initial schema for a single repository's graph."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import LiteralString, Self

from neo4j import (
    AsyncDriver,
    AsyncGraphDatabase,
    AsyncSession,
    NotificationDisabledClassification,
)
from neo4j.exceptions import ConfigurationError

from loregraph.config import Settings
from loregraph.embeddings import DIMENSIONS
from loregraph.errors import SchemaError

UNIQUE_PROPERTIES: dict[LiteralString, tuple[LiteralString, LiteralString]] = {
    "loregraph_evidence_id": ("Evidence", "id"),
    "loregraph_learning_id": ("Learning", "id"),
    "loregraph_learning_revision_id": ("LearningRevision", "id"),
    "loregraph_file_id": ("File", "id"),
    "loregraph_module_id": ("Module", "id"),
    "loregraph_topic_id": ("Topic", "id"),
    "loregraph_topic_key": ("Topic", "key"),
    "loregraph_proposal_id": ("Proposal", "id"),
    "loregraph_extraction_id": ("ExtractionJob", "id"),
    "loregraph_annotation_id": ("ScopeAnnotation", "id"),
    "loregraph_consolidation_id": ("Consolidation", "id"),
    "loregraph_actor_id": ("Actor", "id"),
    "loregraph_member_id": ("AuthMember", "id"),
    "loregraph_member_email": ("AuthMember", "email"),
    "loregraph_member_identity": ("AuthMember", "identity"),
    "loregraph_credential_id": ("AuthCredential", "id"),
    "loregraph_credential_digest": ("AuthCredential", "digest"),
    "loregraph_oauth_client_id": ("OAuthClient", "id"),
    "loregraph_oauth_request_id": ("OAuthRequest", "id"),
}

INDEXES = {
    "loregraph_learning_text": ("FULLTEXT", "SearchableRevision", ["search_text"]),
    "loregraph_learning_vector": ("VECTOR", "SearchableRevision", ["embedding"]),
    "loregraph_evidence_text": ("FULLTEXT", "Evidence", ["text"]),
    "loregraph_learning_creator": ("RANGE", "Learning", ["created_by"]),
}


class Database:
    """The process's Neo4j driver for one repository's database.

    The driver connects and checks the schema on first use, then serves every
    session. Use and close it in the event loop where it was first used.
    """

    def __init__(self, settings: Settings, *, require_schema: bool = True) -> None:
        self.settings = settings
        self._require_schema = require_schema
        self._driver: AsyncDriver | None = None
        self._ready = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def connect(self) -> AsyncDriver:
        if self._driver is None:
            self._driver = _create_driver(self.settings)
        if not self._ready:
            await self._driver.verify_connectivity()
            if self._require_schema:
                async with self._driver.session(
                    database=self.settings.neo4j_database
                ) as session:
                    await check_schema(session)
            self._ready = True
        return self._driver

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession]:
        driver = await self.connect()
        async with driver.session(database=self.settings.neo4j_database) as session:
            yield session

    async def identity(self) -> str:
        """Return the selected database's ID, even when connecting through an alias."""
        async with self.session() as session:
            result = await session.run("CALL db.info() YIELD id RETURN id")
            row = await result.single(strict=True)
            return row["id"]

    async def close(self) -> None:
        driver, self._driver, self._ready = self._driver, None, False
        if driver is not None:
            await driver.close()


def _create_driver(settings: Settings) -> AsyncDriver:
    try:
        return AsyncGraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_username, settings.neo4j_password.get_secret_value()),
            connection_timeout=5,
            connection_acquisition_timeout=10,
            max_transaction_retry_time=10,
            max_connection_pool_size=4,
            # Optional relationship types legitimately do not exist in an empty graph.
            notifications_disabled_classifications=[
                NotificationDisabledClassification.UNRECOGNIZED
            ],
        )
    except ValueError as exc:
        raise ConfigurationError("Invalid Neo4j connection configuration.") from exc


async def check_schema(session: AsyncSession) -> None:
    result = await session.run(
        "SHOW CONSTRAINTS YIELD name, type, entityType, labelsOrTypes, properties"
    )
    constraints = {row["name"]: row for row in await result.data()}
    result = await session.run(
        "SHOW INDEXES YIELD owningConstraint, state "
        "WHERE owningConstraint IS NOT NULL RETURN owningConstraint, state"
    )
    indexes = {row["owningConstraint"]: row["state"] for row in await result.data()}
    result = await session.run(
        "SHOW INDEXES YIELD name, type, state, labelsOrTypes, properties, options"
    )
    indexes_by_name = {row["name"]: row for row in await result.data()}

    problems = []
    for name, (label, prop) in UNIQUE_PROPERTIES.items():
        constraint = constraints.get(name)
        if constraint is None:
            problems.append(f"Missing constraint: {name}.")
        elif (
            constraint["type"] != "NODE_PROPERTY_UNIQUENESS"
            or constraint["entityType"] != "NODE"
            or constraint["labelsOrTypes"] != [label]
            or constraint["properties"] != [prop]
        ):
            problems.append(f"Constraint {name} must make {label}.{prop} unique.")
        elif indexes.get(name) != "ONLINE":
            problems.append(f"The index for {name} is not online.")

    for name, (kind, label, properties) in INDEXES.items():
        index = indexes_by_name.get(name)
        if index is None:
            problems.append(f"Missing index: {name}.")
        elif (
            index["type"] != kind
            or index["state"] != "ONLINE"
            or index["labelsOrTypes"] != [label]
            or index["properties"] != properties
        ):
            problems.append(f"Index {name} has the wrong definition or is not online.")
        elif kind == "VECTOR":
            config = index["options"]["indexConfig"]
            if (
                config.get("vector.dimensions") != DIMENSIONS
                or str(config.get("vector.similarity_function")).lower() != "cosine"
            ):
                problems.append(
                    f"Search index {name} must use {DIMENSIONS}-dimension cosine vectors."
                )

    if problems:
        raise SchemaError("\n".join(problems))


async def check_database(settings: Settings) -> None:
    async with Database(settings) as database:
        await database.connect()


async def initialize_schema(settings: Settings) -> None:
    async with (
        Database(settings, require_schema=False) as database,
        database.session() as session,
    ):
        for name, (label, prop) in UNIQUE_PROPERTIES.items():
            # Identifiers come only from the fixed schema above, never from input.
            result = await session.run(
                f"CREATE CONSTRAINT {name} IF NOT EXISTS "
                f"FOR (node:{label}) REQUIRE node.{prop} IS UNIQUE"
            )
            await result.consume()
        result = await session.run(
            "CREATE FULLTEXT INDEX loregraph_learning_text IF NOT EXISTS "
            "FOR (r:SearchableRevision) ON EACH [r.search_text]"
        )
        await result.consume()
        result = await session.run(
            "CREATE VECTOR INDEX loregraph_learning_vector IF NOT EXISTS "
            "FOR (r:SearchableRevision) ON r.embedding "
            "OPTIONS {indexConfig: {`vector.dimensions`: $dimensions, `vector.similarity_function`: 'cosine'}}",
            dimensions=DIMENSIONS,
        )
        await result.consume()
        result = await session.run(
            "CREATE FULLTEXT INDEX loregraph_evidence_text IF NOT EXISTS "
            "FOR (e:Evidence) ON EACH [e.text]"
        )
        await result.consume()
        result = await session.run(
            "CREATE INDEX loregraph_learning_creator IF NOT EXISTS "
            "FOR (l:Learning) ON (l.created_by)"
        )
        await result.consume()
        result = await session.run("CALL db.awaitIndexes(30)")
        await result.consume()
        await check_schema(session)
