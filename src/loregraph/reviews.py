"""Review states and requests shared by proposals and consolidation decisions."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from loregraph.learnings.models import Text


class ReviewStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    expected_version: PositiveInt = Field(
        description="Version you inspected. The review fails if it changed."
    )
    reason: Text = Field(description="Why you accepted or dismissed it.")
