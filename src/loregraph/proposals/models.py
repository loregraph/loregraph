"""Reviewable suggestions and their durable extraction work."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from loregraph.job_queue import JobStatus
from loregraph.learnings.models import (
    Audience,
    Evidence,
    EvidenceReference,
    EvidenceStance,
    GuidanceContent,
    LearningRef,
    LearningRevision,
    Text,
)
from loregraph.reviews import ReviewStatus


class ProposalAction(StrEnum):
    CREATE = "create"
    REINFORCE = "reinforce"
    REVISE = "revise"


class ProposalContent(GuidanceContent):
    model_config = ConfigDict(extra="forbid", frozen=True)

    audience: Audience = Field(
        default=Audience.SHARED,
        description="Shared repository guidance or a personal preference of the submitter. Preserve the target's audience.",
    )
    quote: Text = Field(
        description="Verbatim passage from the proposal's own evidence that "
        "supports or challenges the guidance."
    )
    evidence_stance: EvidenceStance = Field(
        default=EvidenceStance.SUPPORTS,
        description="Whether the proposal's evidence supports or challenges the "
        "guidance.",
    )
    citations: tuple[EvidenceReference, ...] = Field(
        default=(),
        description="Additional saved sources to cite. Do not repeat the "
        "proposal's own evidence here.",
    )
    action: ProposalAction = Field(
        default=ProposalAction.CREATE,
        description="create a new learning; reinforce the target with new evidence "
        "and unchanged guidance; or revise the target's guidance.",
    )
    target: LearningRef | None = Field(
        default=None,
        description="Current revision to reinforce or revise; null for create.",
    )

    @model_validator(mode="after")
    def valid_target(self) -> "ProposalContent":
        if (self.action == ProposalAction.CREATE) != (self.target is None):
            raise ValueError(
                "Create has no target; reinforce and revise require a target."
            )
        return self


class SynthesisLearning(BaseModel):
    audience: Audience = Audience.SHARED
    created_by: UUID | None = None
    target: LearningRef = Field(description="The learning revision being compared.")
    content: LearningRevision = Field(
        description="That revision's guidance, scope, and evidence."
    )


class SynthesisContext(BaseModel):
    submitted_by: UUID | None = None
    learnings: list[SynthesisLearning] = Field(
        default_factory=list,
        description="Existing guidance related to the new evidence.",
    )
    evidence: list[Evidence] = Field(
        default_factory=list,
        description="Other saved evidence related to the new evidence.",
    )


class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposals: list[ProposalContent] = Field(
        max_length=8,
        description="Distinct suggestions; empty when there is no durable guidance.",
    )
    reason: Text | None = Field(
        default=None,
        description="Why extraction produced these proposals, or none.",
    )

    @model_validator(mode="after")
    def explain_empty_result(self) -> "ExtractionResult":
        if not self.proposals and self.reason is None:
            raise ValueError("An extraction with no proposals must explain why.")
        return self


class Proposal(BaseModel):
    id: UUID = Field(description="Proposal ID.")
    submitted_by: UUID | None = Field(
        default=None, description="Actor who started the extraction, when known."
    )
    proposed_by: UUID | None = Field(
        default=None, description="Service that generated this proposal, when known."
    )
    edited_by: UUID | None = Field(
        default=None, description="Actor who last edited this proposal, when known."
    )
    reviewed_by: UUID | None = Field(
        default=None,
        description="Actor who accepted or dismissed the proposal, when known.",
    )
    status: ReviewStatus = Field(description="Review state.")
    version: PositiveInt = Field(
        description="Increases with each edit or review; send it as expected_version."
    )
    content: ProposalContent = Field(
        description="Current suggestion, including reviewer edits."
    )
    original_content: ProposalContent = Field(
        description="The suggestion as first extracted."
    )
    evidence: Evidence = Field(description="Evidence the proposal was extracted from.")
    related_evidence: list[Evidence] = Field(
        default_factory=list,
        description="Other sources cited by the proposal or its target revision.",
    )
    target_content: LearningRevision | None = Field(
        default=None,
        description="The target revision, for reinforce and revise proposals.",
    )
    created_at: datetime = Field(description="When the proposal was extracted.")
    updated_at: datetime = Field(description="When the proposal last changed.")
    learning_id: UUID | None = Field(
        default=None,
        description="Learning created or changed when the proposal was accepted.",
    )
    review_reason: str | None = Field(
        default=None, description="Reason given when it was accepted or dismissed."
    )


class ProposalEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    expected_version: PositiveInt = Field(
        description="Proposal version you inspected. The edit fails if it changed."
    )
    content: ProposalContent = Field(description="Complete replacement content.")


class ExtractionJob(BaseModel):
    id: UUID = Field(description="Extraction job ID.")
    submitted_by: UUID | None = Field(
        default=None, description="Actor who first queued this extraction, when known."
    )
    status: JobStatus = Field(description="Extraction progress.")
    evidence: Evidence = Field(description="Evidence to extract guidance from.")
    attempts: int = Field(description="Number of times a worker has claimed the job.")
    created_at: datetime = Field(description="When the evidence was queued.")
    updated_at: datetime = Field(description="When the job last changed.")
    error: str | None = Field(default=None, description="Most recent failure.")
    lease_until: datetime | None = Field(
        default=None, description="When the current worker's claim expires."
    )
    result_reason: str | None = Field(
        default=None, description="The extractor's explanation of its result."
    )
