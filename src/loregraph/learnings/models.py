"""Inputs and saved records for explicit coding guidance."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    StringConstraints,
    model_validator,
)

from loregraph.paths import normalize_path, normalize_pattern


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("Must contain non-whitespace text")
    return value


Text = Annotated[str, AfterValidator(_nonblank)]
RepoPath = Annotated[str, AfterValidator(normalize_path)]
Glob = Annotated[str, AfterValidator(normalize_pattern)]


def _unique(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted(set(values)))


Paths = Annotated[tuple[RepoPath, ...], AfterValidator(_unique)]
ModuleNames = Annotated[tuple[Text, ...], AfterValidator(_unique)]


class ScopeKind(StrEnum):
    REPOSITORY = "repository"
    FILE = "file"
    MODULE = "module"


class LearningRelation(StrEnum):
    EXCEPTION_TO = "EXCEPTION_TO"
    SUPERSEDES = "SUPERSEDES"


class LearningScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    files: Paths = Field(
        default=(),
        description="Repository-relative files the guidance applies to. "
        "Leave files and modules empty to apply it to the whole repository.",
    )
    modules: ModuleNames = Field(
        default=(),
        description="Names of defined modules the guidance applies to. "
        "The modules tool lists them.",
    )

    @property
    def repository_wide(self) -> bool:
        return not self.files and not self.modules


class LearningRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    learning_id: UUID = Field(description="ID of the learning.")
    revision: PositiveInt = Field(description="Revision number within that learning.")


def _unique_refs(values: tuple[LearningRef, ...]) -> tuple[LearningRef, ...]:
    return tuple(
        sorted(set(values), key=lambda ref: (str(ref.learning_id), ref.revision))
    )


LearningRefs = Annotated[tuple[LearningRef, ...], AfterValidator(_unique_refs)]


class RevisionContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: LearningScope = Field(
        default_factory=LearningScope,
        description="Where the guidance applies. Omit it for the whole repository.",
    )
    exception_to: LearningRefs = Field(
        default=(),
        description="Current revisions this guidance overrides where their scopes overlap.",
    )
    supersedes: LearningRefs = Field(
        default=(),
        description="Current revisions this guidance permanently replaces everywhere.",
    )

    @model_validator(mode="after")
    def distinct_links(self) -> "RevisionContext":
        if set(self.exception_to) & set(self.supersedes):
            raise ValueError(
                "A revision cannot both except and supersede the same target."
            )
        return self


class ModuleInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Text = Field(description="Module name used in scopes.")
    patterns: Annotated[
        tuple[Glob, ...],
        Field(
            min_length=1,
            description="Repository-relative globs matched against whole paths. "
            "'*' stays within one directory; '**' spans directories.",
        ),
        AfterValidator(_unique),
    ]


TopicName = Annotated[str, StringConstraints(min_length=1, max_length=80)]


class TopicInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Annotated[TopicName, StringConstraints(strip_whitespace=True)] = Field(
        description="The topic's display name."
    )
    description: Text | None = Field(
        default=None, description="Which learnings this topic covers."
    )


class Topic(TopicInput):
    id: UUID = Field(description="Stable topic ID within the repository.")


TOPIC_NAMES_SCHEMA_KEY = "x-loregraph-topic-names"
TopicNames = Annotated[
    tuple[TopicName, ...],
    AfterValidator(_unique),
    Field(json_schema_extra={TOPIC_NAMES_SCHEMA_KEY: True}),
]


class TopicAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    expected_topic_names: TopicNames = Field(
        description="Topic names shown before this edit."
    )
    topic_names: TopicNames = Field(
        description="The learning's replacement topic list."
    )


class Audience(StrEnum):
    SHARED = "shared"
    PERSONAL = "personal"


class LearningStatus(StrEnum):
    ACTIVE = "active"
    RETIRED = "retired"


class Derivation(StrEnum):
    EXPLICIT = "explicit"
    INFERRED = "inferred"


class EvidenceStance(StrEnum):
    SUPPORTS = "supports"
    CHALLENGES = "challenges"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ScopeTag(StrEnum):
    HIGH_VOLUME = "high_volume"
    SHARED_INFRASTRUCTURE = "shared_infrastructure"
    CONCURRENCY_SENSITIVE = "concurrency_sensitive"
    SECURITY_BOUNDARY = "security_boundary"
    COMPATIBILITY_BOUNDARY = "compatibility_boundary"
    GENERATED = "generated"


class ScopeAnnotation(BaseModel):
    """An evidence-backed assessment of specific files or modules."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scope: LearningScope = Field(
        description="Files or modules the assessment describes; name at least one."
    )
    tags: tuple[ScopeTag, ...] = Field(
        default=(), description="Traits of the code in this scope."
    )
    risk_level: RiskLevel | None = Field(
        default=None, description="How much care changes in this scope need."
    )
    derivation: Derivation = Field(
        default=Derivation.INFERRED,
        description="explicit when the evidence states this assessment; "
        "inferred when it interprets the evidence.",
    )
    reason: Text = Field(description="Why the scope has these traits or this risk.")
    applicability: Text = Field(
        description="Which operations or changes the assessment concerns."
    )
    limitation: Text | None = Field(
        default=None, description="Cases the assessment does not cover."
    )

    @model_validator(mode="after")
    def scoped_assessment(self) -> "ScopeAnnotation":
        if self.scope.repository_wide:
            raise ValueError("An annotation must name files or modules.")
        if not self.tags and self.risk_level is None:
            raise ValueError("An annotation needs a tag or risk level.")
        if len(set(self.tags)) != len(self.tags):
            raise ValueError("Annotation tags must be distinct.")
        return self


def _ordered_annotations(
    values: tuple[ScopeAnnotation, ...],
) -> tuple[ScopeAnnotation, ...]:
    # Graph traversal order must not turn an unchanged submission into a revision.
    return tuple(sorted(values, key=lambda value: value.model_dump_json()))


class GuidanceContent(RevisionContext):
    guidance: Text = Field(
        description="The rule, preference, or risk an agent should act on."
    )
    rationale: Text | None = Field(
        default=None, description="Why the guidance matters, when the evidence says."
    )
    applicability: Text | None = Field(
        default=None, description="The condition under which the guidance applies."
    )
    limitation: Text | None = Field(
        default=None, description="Known exceptions or boundaries of the guidance."
    )
    derivation: Derivation = Field(
        default=Derivation.EXPLICIT,
        description="explicit when the evidence states the guidance; "
        "inferred when the guidance generalizes beyond its wording.",
    )
    rationale_derivation: Derivation = Field(
        default=Derivation.EXPLICIT,
        description="explicit when the evidence states the rationale; "
        "inferred when the rationale is a proposed explanation.",
    )
    annotations: Annotated[
        tuple[ScopeAnnotation, ...], AfterValidator(_ordered_annotations)
    ] = Field(
        default=(),
        description="Assessments of specific files or modules supported by this "
        "revision's evidence. The list replaces the previous revision's annotations.",
    )


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class EvidenceContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: Text = Field(description="Stable ID of this message.")
    role: MessageRole = Field(
        description="Who wrote the message. Assistant messages explain context; "
        "they are not user decisions."
    )
    text: Text = Field(description="The message text, preserved exactly.")


class EvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: Text = Field(
        description="Stable ID for this exact excerpt. Reuse it only to retry an "
        "identical submission."
    )
    text: Text = Field(description="Original feedback, preserved exactly.")
    files: Paths = Field(
        default=(),
        description="Files the feedback referred to. This records where it came "
        "from; it does not set the guidance scope.",
    )
    context: tuple[EvidenceContext, ...] = Field(
        default=(),
        description="Earlier messages that show what the feedback corrected.",
    )


class EvidenceReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: Text = Field(description="Source ID of saved evidence.")
    quote: Text = Field(description="Passage that occurs verbatim in that evidence.")
    stance: EvidenceStance = Field(
        default=EvidenceStance.SUPPORTS,
        description="Whether the source supports or challenges the guidance.",
    )


class LearningSubmission(GuidanceContent):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: EvidenceInput = Field(
        description="Primary evidence, saved before the guidance."
    )
    quote: Text | None = Field(
        default=None,
        description="Verbatim passage from the primary evidence. Omit it to cite "
        "the whole text.",
    )
    evidence_stance: EvidenceStance = Field(
        default=EvidenceStance.SUPPORTS,
        description="Whether the primary evidence supports or challenges the guidance.",
    )
    citations: tuple[EvidenceReference, ...] = Field(
        default=(),
        description="Other saved sources to cite, each with a verbatim quote.",
    )


class RememberInput(LearningSubmission):
    audience: Audience = Field(
        default=Audience.SHARED,
        exclude_if=lambda value: value == Audience.SHARED,
        description="Use personal for the current user's own preferences. Teammates can read them. Use shared for team guidance.",
    )
    topic_names: TopicNames = Field(
        default=(),
        exclude_if=lambda names: not names,
        description="Existing topic names from the catalog. Used when creating the learning.",
    )


class ReviseInput(LearningSubmission):
    expected_revision: PositiveInt = Field(
        description="Current revision number you inspected. The edit fails if the "
        "learning has changed since."
    )
    topic_assignment: TopicAssignment | None = Field(
        default=None,
        exclude_if=lambda assignment: assignment is None,
        description="Explicit topic edit. Omit to preserve the learning's current topics.",
    )


class RetireInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    expected_revision: PositiveInt = Field(
        description="Current revision number you inspected. Retirement fails if the "
        "learning has changed since."
    )
    reason: Text = Field(description="Why the guidance should no longer apply.")


class Evidence(EvidenceInput):
    id: UUID = Field(description="Database ID of the evidence.")
    created_at: datetime = Field(description="When the evidence was first saved.")
    submitted_by: UUID | None = Field(
        default=None, description="Actor who first recorded this source, when known."
    )


class EvidenceCitation(BaseModel):
    evidence: Evidence = Field(description="The cited evidence.")
    quote: Text = Field(description="Verbatim passage cited from the evidence.")
    stance: EvidenceStance = Field(
        default=EvidenceStance.SUPPORTS,
        description="Whether the source supports or challenges the revision.",
    )


class LearningRevision(GuidanceContent):
    # Stored revisions also carry search text, embeddings, and bookkeeping fields.
    model_config = ConfigDict(extra="ignore")

    id: UUID = Field(description="Database ID of this revision.")
    number: PositiveInt = Field(
        description="Revision number within the learning, starting at 1."
    )
    created_at: datetime = Field(description="When this revision was saved.")
    created_by: UUID | None = Field(
        default=None,
        description="Actor who saved or approved this revision, when known.",
    )
    evidence: Evidence = Field(
        description="Primary evidence submitted with this revision."
    )
    citations: tuple[EvidenceCitation, ...] = Field(
        default=(),
        description="Every source this revision cites, with quotes and stances.",
    )


class Learning(BaseModel):
    id: UUID = Field(description="Learning ID; it stays the same across revisions.")
    audience: Audience = Audience.SHARED
    status: LearningStatus = Field(
        description="active learnings can be recalled; retired ones remain only "
        "for history."
    )
    current_revision: PositiveInt = Field(description="Number of the latest revision.")
    created_at: datetime = Field(description="When the learning was created.")
    updated_at: datetime = Field(description="When the learning last changed.")
    created_by: UUID | None = Field(
        default=None,
        description="Actor whose submission created this learning, when known.",
    )
    retired_by: UUID | None = Field(
        default=None, description="Actor who retired this learning, when known."
    )
    retired_at: datetime | None = Field(
        default=None, description="When the learning was retired."
    )
    retirement_reason: Text | None = Field(
        default=None, description="Why the learning was retired."
    )
    superseded_by: LearningRefs = Field(
        default=(),
        description="Revisions of other learnings that replace the current revision.",
    )
    revisions: list[LearningRevision] = Field(
        description="Every revision, oldest first."
    )
    topics: tuple[Topic, ...] = Field(
        default=(),
        description="Optional topics shared by all revisions of this learning.",
    )


class ActiveLearning(GuidanceContent):
    model_config = ConfigDict(extra="ignore")

    id: UUID = Field(description="Learning ID.")
    audience: Audience = Audience.SHARED
    created_by: UUID | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    revision: PositiveInt = Field(description="Current revision number.")
    evidence_id: UUID = Field(
        description="Database ID of the revision's primary evidence."
    )
    evidence_ids: tuple[UUID, ...] = Field(
        default=(), description="Database IDs of all evidence the revision cites."
    )
    supporting_sources: int = Field(
        default=1, description="Number of sources that support the revision."
    )
    challenging_sources: int = Field(
        default=0, description="Number of sources that challenge the revision."
    )
    topics: tuple[Topic, ...] = Field(
        default=(),
        exclude_if=lambda topics: not topics,
        description="Existing topics assigned to the learning.",
    )


class RecallInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    audience: Audience | None = Field(
        default=None,
        description="Default: shared guidance and your own preferences. Select shared or personal to narrow results.",
    )
    creator: UUID | None = Field(
        default=None,
        description="With audience personal, look up this person's preferences by ID from actor_list. Defaults to you.",
    )
    files: Paths = Field(
        default=(),
        description="Known repository-relative files. Their paths also select matching modules.",
    )
    query: Text | None = Field(
        default=None,
        description="Task description used for keyword and semantic search.",
    )
    topic_names: TopicNames = Field(
        default=(),
        exclude_if=lambda names: not names,
        description="Existing topic names from the catalog. Browse their learnings when used alone, "
        "or use them as ranking hints alongside task text or files.",
    )
    limit: int = Field(
        default=8, ge=1, le=100, description="Maximum number of learnings to return."
    )
    max_chars: int = Field(
        default=6000,
        ge=512,
        le=100000,
        description="Maximum characters in the returned JSON. Items that do not fit "
        "are counted as omitted.",
    )
    explain: bool = Field(
        default=False,
        description="Include each learning's search channel ranks and scores.",
    )

    @model_validator(mode="after")
    def has_context(self) -> "RecallInput":
        if not (self.files or self.query or self.topic_names):
            raise ValueError("Provide task text, files, or topics.")
        return self


class RetrievalChannel(StrEnum):
    GRAPH = "graph"
    KEYWORD = "keyword"
    VECTOR = "vector"
    TOPIC = "topic"


class RetrievalMatch(BaseModel):
    channel: RetrievalChannel = Field(description="Search method that found it.")
    rank: PositiveInt = Field(
        description="Rank within that channel; equal scores share a rank."
    )
    score: float = Field(description="Raw score from that channel.")


class ScopeMatch(BaseModel):
    file: RepoPath = Field(description="Requested file that matched.")
    kind: ScopeKind = Field(
        description="How it matched: the whole repository, the exact file, or a module."
    )
    module: str | None = Field(
        default=None, description="Matching module name, for module matches."
    )
    pattern: str | None = Field(
        default=None, description="Module glob that matched the file."
    )


class RecalledLearning(ActiveLearning):
    matches: list[ScopeMatch] = Field(
        description="Why the learning applies to each requested file."
    )
    retrieval: list[RetrievalMatch] = Field(
        default_factory=list,
        description="Search ranks and scores, when explain is set.",
    )


class SuppressedMatch(BaseModel):
    learning: LearningRef = Field(
        description="Revision that was not recalled for this file."
    )
    file: RepoPath = Field(description="File for which it was suppressed.")
    relation: LearningRelation = Field(
        description="Whether an exception or a replacement suppressed it."
    )
    by: tuple[LearningRef, ...] = Field(
        description="Revisions that caused the suppression."
    )


class RecalledAnnotation(ScopeAnnotation):
    audience: Audience = Audience.SHARED
    created_by: UUID | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    learning: LearningRef = Field(
        description="Revision whose evidence supports this assessment."
    )
    guidance: Text = Field(description="Guidance of that revision.")
    matches: list[ScopeMatch] = Field(
        description="Requested files the assessment covers."
    )


class RecalledConflict(BaseModel):
    audience: Audience = Audience.SHARED
    id: UUID = Field(description="ID of the consolidation review that flagged it.")
    inputs: tuple[LearningRef, ...] = Field(
        description="The two conflicting revisions."
    )
    reason: Text = Field(description="Reviewed explanation of the disagreement.")
    guidance: tuple[str, ...] = Field(
        description="Guidance of each input, in the same order as inputs."
    )


class RecallResult(BaseModel):
    files: Paths = Field(description="Requested files after normalization.")
    learnings: list[RecalledLearning] = Field(
        description="Applicable guidance, most relevant first."
    )
    suppressed: list[SuppressedMatch] = Field(
        description="Matches removed by exceptions or replacements."
    )
    scope_checked: bool = Field(
        default=True,
        description="False when no files were given, so scope was not checked.",
    )
    omitted: int = Field(
        default=0,
        description="Applicable learnings left out by the limit or character budget.",
    )
    omitted_explanations: int = Field(
        default=0, description="Suppression explanations left out by the budget."
    )
    annotations: list[RecalledAnnotation] = Field(
        default_factory=list,
        description="File and module assessments from the recalled guidance.",
    )
    omitted_annotations: int = Field(
        default=0, description="Assessments left out by the character budget."
    )
    conflicts: list[RecalledConflict] = Field(
        default_factory=list,
        description="Reviewed, unresolved disagreements involving recalled guidance.",
    )
    omitted_conflicts: int = Field(
        default=0, description="Conflicts left out by the character budget."
    )

    def context_json(self) -> str:
        # Only matched assessments belong in task context. Inspection retains all.
        return self.model_dump_json(exclude={"learnings": {"__all__": {"annotations"}}})
