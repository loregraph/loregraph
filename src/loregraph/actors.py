"""Repository-local attribution for writes by people and workers."""

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from neo4j import AsyncManagedTransaction
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from loregraph.errors import LearningConflict

ActorName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class ActorKind(StrEnum):
    LOCAL = "local"
    VERIFIED_PERSON = "verified_person"
    SERVICE = "service"


class Actor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID = Field(description="Stable actor ID within this repository.")
    kind: ActorKind = Field(description="How LoreGraph identifies this contributor.")
    name: ActorName = Field(description="Display name of the contributor or service.")


EXTRACTION_ACTOR = Actor(
    id=UUID("5b17956b-2955-4eb9-b208-43dd25e5d036"),
    kind=ActorKind.SERVICE,
    name="Extraction worker",
)
CONSOLIDATION_ACTOR = Actor(
    id=UUID("1fb0cdf4-b5ad-4430-9b60-a846380a5b1e"),
    kind=ActorKind.SERVICE,
    name="Consolidation worker",
)


async def record_actor(tx: AsyncManagedTransaction, actor: Actor | None) -> str | None:
    if actor is None:
        return None
    result = await tx.run(
        "MERGE (a:Actor {id: $id}) ON CREATE SET a.kind = $kind, a.name = $name "
        "WITH a WHERE a.kind = $kind "
        "FOREACH (_ IN CASE WHEN a.name <> $name THEN [1] ELSE [] END | SET a.name = $name) "
        "RETURN a.id AS id",
        id=str(actor.id),
        kind=actor.kind.value,
        name=actor.name,
    )
    row = await result.single()
    if row is None:
        raise LearningConflict(
            "That actor ID already belongs to a different kind of actor."
        )
    return row["id"]


async def list_actors(tx: AsyncManagedTransaction) -> list[Actor]:
    result = await tx.run(
        "MATCH (a:Actor) RETURN a.id AS id, a.kind AS kind, a.name AS name "
        "ORDER BY toLower(a.name), a.id"
    )
    return [Actor.model_validate(row) for row in await result.data()]
