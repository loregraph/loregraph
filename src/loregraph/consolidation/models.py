"""Review decisions concerning two pinned learning revisions."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from loregraph.job_queue import JobStatus
from loregraph.learnings.models import (
    EvidenceReference,
    GuidanceContent,
    LearningRef,
    Text,
)
from loregraph.proposals.models import SynthesisLearning
from loregraph.reviews import ReviewStatus


class ConsolidationAction(StrEnum):
    KEEP = "keep"
    RETIRE = "retire"
    MERGE = "merge"
    EXCEPTION = "exception"
    SUPERSEDE = "supersede"
    CONFLICT = "conflict"


class HistoryOutcome(StrEnum):
    AUTOMATIC_KEEP = "automatic_keep"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"


class ConsolidationSummary(BaseModel):
    id: UUID = Field(description="Consolidation ID.")
    outcome: HistoryOutcome = Field(
        description="automatic_keep when the model kept both rules; otherwise the "
        "reviewer's decision."
    )
    updated_at: datetime = Field(description="When the decision was final.")
    inputs: tuple[LearningRef, LearningRef] = Field(
        description="The two compared revisions."
    )
    rules: tuple[str, str] = Field(
        description="Shortened guidance of each input, in the same order."
    )


class ConsolidationHistoryPair(BaseModel):
    latest: ConsolidationSummary
    earlier: list[ConsolidationSummary]


class ConsolidationHistoryPage(BaseModel):
    pairs: list[ConsolidationHistoryPair]
    previous_offset: int | None
    next_offset: int | None


class ConsolidationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action: ConsolidationAction = Field(
        description="keep both rules; retire inputs that only record one-off "
        "requirements; merge them; make one an exception to the other; supersede "
        "one with the other; or flag a conflict."
    )
    reason: Text = Field(
        description="What the evidence decided and why this action follows."
    )
    target: LearningRef | None = Field(
        default=None,
        description="Input revision that receives the new content, for merge, "
        "exception, and supersede; null otherwise.",
    )
    retire_targets: tuple[LearningRef, ...] = Field(
        default=(),
        max_length=2,
        description="Input revisions to retire, for retire; empty otherwise.",
    )
    content: GuidanceContent | None = Field(
        default=None,
        description="Complete new guidance for the target, for merge, exception, "
        "and supersede; null otherwise.",
    )
    citations: tuple[EvidenceReference, ...] = Field(
        default=(),
        description="Evidence for the new content, each with a verbatim quote; "
        "empty when there is no new content.",
    )

    @model_validator(mode="after")
    def decision_shape(self) -> "ConsolidationDecision":
        if self.action == ConsolidationAction.RETIRE:
            if not self.retire_targets or len(set(self.retire_targets)) != len(
                self.retire_targets
            ):
                raise ValueError("Retirement needs one or two distinct pinned inputs.")
            if self.target is not None or self.content is not None or self.citations:
                raise ValueError(
                    "Retirement uses the pinned evidence and has no replacement content."
                )
            return self
        if self.retire_targets:
            raise ValueError("Only retirement can name inputs to retire.")
        changes = self.action in (
            ConsolidationAction.MERGE,
            ConsolidationAction.EXCEPTION,
            ConsolidationAction.SUPERSEDE,
        )
        if changes != (
            self.target is not None
            and self.content is not None
            and bool(self.citations)
        ):
            raise ValueError(
                "A change needs a target, complete content, and citations."
            )
        if not changes and (
            self.target is not None or self.content is not None or self.citations
        ):
            raise ValueError("Keep and conflict decisions do not rewrite guidance.")
        return self


class ConsolidationEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    expected_version: PositiveInt = Field(
        description="Consolidation version you inspected. The edit fails if it changed."
    )
    decision: ConsolidationDecision = Field(
        description="Complete replacement decision."
    )


class Consolidation(BaseModel):
    id: UUID = Field(description="Consolidation ID.")
    proposed_by: UUID | None = Field(
        default=None, description="Service that generated this decision, when known."
    )
    edited_by: UUID | None = Field(
        default=None, description="Actor who last edited this decision, when known."
    )
    reviewed_by: UUID | None = Field(
        default=None,
        description="Actor who accepted or dismissed the decision, when known.",
    )
    inputs: tuple[LearningRef, LearningRef] = Field(
        description="The two pinned revisions being compared."
    )
    inputs_current: bool = Field(
        default=True, description="Whether both pinned revisions are still in recall."
    )
    status: JobStatus = Field(description="Comparison progress.")
    attempts: int = Field(description="Number of times a worker has claimed it.")
    version: PositiveInt = Field(
        description="Increases with each edit or review; send it as expected_version."
    )
    prompt_version: PositiveInt = Field(
        default=1, description="Version of the comparison instructions used."
    )
    created_at: datetime = Field(description="When the pair was queued.")
    updated_at: datetime = Field(description="When the comparison last changed.")
    lease_until: datetime | None = Field(
        default=None, description="When the current worker's claim expires."
    )
    error: str | None = Field(default=None, description="Most recent failure.")
    decision: ConsolidationDecision | None = Field(
        default=None, description="Current decision, including reviewer edits."
    )
    original_decision: ConsolidationDecision | None = Field(
        default=None, description="The decision as first produced."
    )
    review_status: ReviewStatus | None = Field(
        default=None,
        description="Review state; null until a decision needs review and for "
        "automatic keep decisions.",
    )
    review_reason: str | None = Field(
        default=None, description="Reason given when it was accepted or dismissed."
    )
    sources: list[SynthesisLearning] = Field(
        default_factory=list,
        description="Both input revisions with their guidance and evidence.",
    )
