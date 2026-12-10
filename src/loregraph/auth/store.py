"""Manage invitation membership and revocable credentials in the repository."""

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID, uuid4

from neo4j import AsyncManagedTransaction
from pydantic import BaseModel, Field

from loregraph.actors import Actor, ActorKind, record_actor
from loregraph.db import Database

BROWSER_TTL = timedelta(hours=12)
PERSONAL_TTL = timedelta(days=90)


class CredentialKind(StrEnum):
    BROWSER = "browser"
    PERSONAL = "personal"


class Credential(BaseModel):
    secret: str = Field(repr=False)
    expires_at: datetime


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
    expires_at: datetime,
) -> bool:
    result = await tx.run(
        "MATCH (m:AuthMember {id: $actor}) "
        "SET m._lock = true REMOVE m._lock "
        "WITH m WHERE m.enabled AND m.identity IS NOT NULL "
        "CREATE (m)-[:HAS_CREDENTIAL]->(:AuthCredential "
        "{id: $id, digest: $digest, kind: $kind, expires_at: $expires}) "
        "RETURN m.id AS id",
        actor=actor_id,
        id=str(uuid4()),
        digest=digest,
        kind=kind.value,
        expires=expires_at,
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

    async def issue(self, actor_id: UUID, kind: CredentialKind) -> Credential | None:
        secret = token_urlsafe(32)
        ttl = BROWSER_TTL if kind == CredentialKind.BROWSER else PERSONAL_TTL
        expires_at = datetime.now(UTC) + ttl
        async with self.database.session() as session:
            saved = await session.execute_write(
                _issue, str(actor_id), _digest(secret), kind, expires_at
            )
        if not saved:
            return None
        return Credential(secret=secret, expires_at=expires_at)

    async def resolve(self, secret: str, kind: CredentialKind) -> Actor | None:
        if len(secret) != 43:
            return None
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (c:AuthCredential {digest: $digest})<-[:HAS_CREDENTIAL]-(m:AuthMember) "
                "MATCH (a:Actor {id: m.id}) "
                "WHERE c.kind = $kind AND c.expires_at > $now AND m.enabled "
                "RETURN a.id AS id, a.kind AS kind, a.name AS name",
                digest=_digest(secret),
                kind=kind.value,
                now=datetime.now(UTC),
            )
            row = await result.single()
        return Actor.model_validate(row.data()) if row else None

    async def personal_tokens(self, actor_id: UUID) -> list[UUID]:
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (:AuthMember {id: $actor})-[:HAS_CREDENTIAL]->(c:AuthCredential) "
                "WHERE c.kind = $kind AND c.expires_at > $now RETURN c.id AS id "
                "ORDER BY c.expires_at DESC",
                actor=str(actor_id),
                kind=CredentialKind.PERSONAL.value,
                now=datetime.now(UTC),
            )
            return [UUID(row["id"]) for row in await result.data()]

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
                    digest=_digest(secret),
                    kind=CredentialKind.BROWSER.value,
                )
            ).consume()


def _digest(secret: str) -> str:
    return sha256(secret.encode()).hexdigest()
