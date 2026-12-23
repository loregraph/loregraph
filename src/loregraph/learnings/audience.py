"""Audience controls automatic recall and editing. Everyone can inspect a preference."""

from dataclasses import dataclass
from typing import LiteralString
from uuid import UUID

from loregraph.actors import Actor, ActorKind
from loregraph.errors import LearningError, LearningForbidden
from loregraph.learnings.models import Audience


def require_owner(
    audience: Audience, creator: UUID | None, actor: Actor | None
) -> None:
    if audience == Audience.PERSONAL and (
        actor is None or actor.kind == ActorKind.SERVICE or actor.id != creator
    ):
        raise LearningForbidden(
            "Only the creator can change a personal preference. Sign in or configure a local actor."
        )


# Older learnings have no audience. Personal preferences always belong to the
# learning's original creator, even when a worker prepared the revision.
AUDIENCE_MATCH: LiteralString = (
    "(($shared AND coalesce(l.audience, 'shared') = 'shared') "
    "OR (l.audience = 'personal' AND l.created_by = $personal_creator))"
)


@dataclass(frozen=True)
class AudienceFilter:
    shared: bool = True
    personal_creator: UUID | None = None

    @classmethod
    def for_query(
        cls, actor_id: UUID | None, audience: Audience | None, creator: UUID | None
    ) -> "AudienceFilter":
        if creator is not None and audience != Audience.PERSONAL:
            raise LearningError("Use creator with audience personal.")
        return cls(
            shared=audience != Audience.PERSONAL,
            personal_creator=None
            if audience == Audience.SHARED
            else creator or actor_id,
        )

    def parameters(self) -> dict[str, bool | str | None]:
        return {
            "shared": self.shared,
            "personal_creator": str(self.personal_creator)
            if self.personal_creator
            else None,
        }
