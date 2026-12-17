"""Manage invitation membership and revocable credentials in the repository."""

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID, uuid4

from neo4j import AsyncManagedTransaction
from neo4j.time import DateTime
from pydantic import BaseModel, Field, field_validator

from loregraph.actors import Actor, ActorKind, record_actor
from loregraph.db import Database

BROWSER_TTL = timedelta(hours=12)
PERSONAL_TTL = timedelta(days=90)
TOKEN_PREFIX_LENGTH = 6
LAST_USED_INTERVAL = timedelta(hours=1)
_UNEXPIRED = "(c.expires_at IS NULL OR c.expires_at > $now)"


class CredentialKind(StrEnum):
    BROWSER = "browser"
    PERSONAL = "personal"
    OAUTH_CODE = "oauth_code"
    OAUTH_GRANT = "oauth_grant"
    OAUTH_ACCESS = "oauth_access"
    OAUTH_REFRESH = "oauth_refresh"


def native_time(value: object) -> object:
    """Convert a Neo4j datetime so Pydantic can validate it."""
    return value.to_native() if isinstance(value, DateTime) else value


class Credential(BaseModel):
    secret: str = Field(repr=False)
    expires_at: datetime | None


class PersonalToken(BaseModel):
    id: UUID
    name: str | None
    prefix: str | None
    created_at: datetime | None
    expires_at: datetime | None
    last_used_at: datetime | None

    @field_validator("created_at", "expires_at", "last_used_at", mode="before")
    @classmethod
    def _native(cls, value: object) -> object:
        return native_time(value)


async def _identify(
    tx: AsyncManagedTransaction, identity: str, email: str, name: str
) -> Actor | None:
    result = await tx.run(
        "OPTIONAL MATCH (known:AuthMember {identity: $identity}) "
        "OPTIONAL MATCH (invited:AuthMember {email: $email}) "
        "WITH coalesce(known, invited) AS m WHERE m IS NOT NULL "
        "SET m._lock = true REMOVE m._lock "
        "WITH m WHERE m.enabled AND (m.identity IS NULL OR m.identity = $identity) "
        "SET m.identity = $identity RETURN m.id AS id",
        identity=identity,
        email=email.casefold(),
    )
    row = await result.single()
    if row is None:
        return None
    actor = Actor(id=row["id"], kind=ActorKind.VERIFIED_PERSON, name=name)
    await record_actor(tx, actor)
    return actor


async def _issue(
    tx: AsyncManagedTransaction,
    actor_id: str,
    digest: str,
    kind: CredentialKind,
    created_at: datetime,
    expires_at: datetime | None,
    name: str | None,
    prefix: str | None,
) -> bool:
    result = await tx.run(
        "MATCH (m:AuthMember {id: $actor}) "
        "SET m._lock = true REMOVE m._lock "
        "WITH m WHERE m.enabled AND m.identity IS NOT NULL "
        "CREATE (m)-[:HAS_CREDENTIAL]->(:AuthCredential "
        "{id: $id, digest: $digest, kind: $kind, created_at: $created, "
        "expires_at: $expires, name: $name, prefix: $prefix}) "
        "RETURN m.id AS id",
        actor=actor_id,
        id=str(uuid4()),
        digest=digest,
        kind=kind.value,
        created=created_at,
        expires=expires_at,
        name=name,
        prefix=prefix,
    )
    return await result.single() is not None


class AuthStore:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def invite(self, email: str) -> None:
        async with self.database.session() as session:
            await (
                await session.run(
                    "MERGE (m:AuthMember {email: $email}) "
                    "ON CREATE SET m.id = $id SET m.enabled = true",
                    email=email.strip().casefold(),
                    id=str(uuid4()),
                )
            ).consume()

    async def revoke(self, email: str) -> bool:
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (m:AuthMember {email: $email}) SET m.enabled = false "
                "WITH m OPTIONAL MATCH (m)-[:HAS_CREDENTIAL]->(c:AuthCredential) "
                "DETACH DELETE c RETURN DISTINCT m.id AS id",
                email=email.strip().casefold(),
            )
            return await result.single() is not None

    async def identify(self, identity: str, email: str, name: str) -> Actor | None:
        async with self.database.session() as session:
            return await session.execute_write(_identify, identity, email, name)

    async def issue(
        self,
        actor_id: UUID,
        kind: CredentialKind,
        *,
        name: str | None = None,
        lifetime: timedelta | None = PERSONAL_TTL,
    ) -> Credential | None:
        """Issue a credential. Personal tokens with no lifetime never expire."""
        secret = token_urlsafe(32)
        now = datetime.now(UTC)
        ttl = BROWSER_TTL if kind == CredentialKind.BROWSER else lifetime
        expires_at = now + ttl if ttl is not None else None
        async with self.database.session() as session:
            saved = await session.execute_write(
                _issue,
                str(actor_id),
                digest_secret(secret),
                kind,
                now,
                expires_at,
                name if kind == CredentialKind.PERSONAL else None,
                secret[:TOKEN_PREFIX_LENGTH]
                if kind == CredentialKind.PERSONAL
                else None,
            )
        if not saved:
            return None
        return Credential(secret=secret, expires_at=expires_at)

    async def resolve(self, secret: str, kind: CredentialKind) -> Actor | None:
        if len(secret) != 43:
            return None
        now = datetime.now(UTC)
        async with self.database.session() as session:
            # Agents resolve their token on every MCP request. Marking the use at
            # most hourly keeps "last used" accurate enough without a write each time.
            result = await session.run(
                "MATCH (c:AuthCredential {digest: $digest})<-[:HAS_CREDENTIAL]-(m:AuthMember) "
                "MATCH (a:Actor {id: m.id}) "
                f"WHERE c.kind = $kind AND {_UNEXPIRED} AND m.enabled "
                "FOREACH (_ IN CASE WHEN $track AND coalesce(c.last_used_at < $stale, true) "
                "THEN [1] ELSE [] END | SET c.last_used_at = $now) "
                "RETURN a.id AS id, a.kind AS kind, a.name AS name",
                digest=digest_secret(secret),
                kind=kind.value,
                now=now,
                track=kind == CredentialKind.PERSONAL,
                stale=now - LAST_USED_INTERVAL,
            )
            row = await result.single()
        return Actor.model_validate(row.data()) if row else None

    async def personal_tokens(self, actor_id: UUID) -> list[PersonalToken]:
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (:AuthMember {id: $actor})-[:HAS_CREDENTIAL]->(c:AuthCredential) "
                f"WHERE c.kind = $kind AND {_UNEXPIRED} "
                "RETURN c.id AS id, c.name AS name, c.prefix AS prefix, "
                "c.created_at AS created_at, c.expires_at AS expires_at, "
                "c.last_used_at AS last_used_at "
                "ORDER BY c.created_at IS NULL, c.created_at DESC, c.expires_at DESC",
                actor=str(actor_id),
                kind=CredentialKind.PERSONAL.value,
                now=datetime.now(UTC),
            )
            return [PersonalToken.model_validate(row) for row in await result.data()]

    async def email(self, actor_id: UUID) -> str | None:
        """Return the invited email address of a member."""
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (m:AuthMember {id: $actor}) RETURN m.email AS email",
                actor=str(actor_id),
            )
            row = await result.single()
        return row["email"] if row else None

    async def rename_personal(
        self, actor_id: UUID, identifier: UUID, name: str
    ) -> bool:
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (:AuthMember {id: $actor})-[:HAS_CREDENTIAL]->"
                "(c:AuthCredential {id: $id, kind: $kind}) "
                f"WHERE {_UNEXPIRED} SET c.name = $name RETURN c.id AS id",
                actor=str(actor_id),
                id=str(identifier),
                kind=CredentialKind.PERSONAL.value,
                now=datetime.now(UTC),
                name=name,
            )
            return await result.single() is not None

    async def revoke_personal(self, actor_id: UUID, identifier: UUID) -> None:
        async with self.database.session() as session:
            await (
                await session.run(
                    "MATCH (:AuthMember {id: $actor})-[:HAS_CREDENTIAL]->"
                    "(c:AuthCredential {id: $id, kind: $kind}) DETACH DELETE c",
                    actor=str(actor_id),
                    id=str(identifier),
                    kind=CredentialKind.PERSONAL.value,
                )
            ).consume()

    async def logout(self, secret: str) -> None:
        async with self.database.session() as session:
            await (
                await session.run(
                    "MATCH (c:AuthCredential {digest: $digest, kind: $kind}) DETACH DELETE c",
                    digest=digest_secret(secret),
                    kind=CredentialKind.BROWSER.value,
                )
            ).consume()


def digest_secret(secret: str) -> str:
    return sha256(secret.encode()).hexdigest()
