"""MCP tools use the same application functions as the CLI."""

from collections.abc import AsyncGenerator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from copy import deepcopy
from typing import Annotated, Any, override
from uuid import UUID

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AuthProvider
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.base import Tool
from mcp_types import ListToolsRequest
from pydantic import Field

from loregraph.actors import Actor, list_actors
from loregraph.config import Settings
from loregraph.consolidation.models import Consolidation, ConsolidationEdit
from loregraph.consolidation.store import ConsolidationStore
from loregraph.db import Database
from loregraph.errors import failure_message
from loregraph.job_queue import JobStatus
from loregraph.learnings.audience import AudienceFilter
from loregraph.learnings.models import (
    TOPIC_NAMES_SCHEMA_KEY,
    ActiveLearning,
    Audience,
    EvidenceInput,
    Learning,
    ModuleInput,
    RecalledAnnotation,
    RecallInput,
    RememberInput,
    RetireInput,
    ReviseInput,
    Topic,
)
from loregraph.learnings.scopes import ModuleStore
from loregraph.learnings.store import LearningStore
from loregraph.learnings.topics import TopicStore
from loregraph.proposals.models import ExtractionJob, Proposal, ProposalEdit
from loregraph.proposals.store import ProposalStore
from loregraph.reviews import ReviewRequest, ReviewStatus

LearningId = Annotated[UUID, Field(description="ID of the learning to act on.")]
ProposalId = Annotated[UUID, Field(description="Proposal ID from proposal_list.")]
ConsolidationId = Annotated[
    UUID, Field(description="Consolidation ID from consolidation_list.")
]


async def _call[T](operation: Coroutine[Any, Any, T]) -> T:
    try:
        return await operation
    except Exception as exc:
        message = failure_message(exc)
        if message is None:
            raise
        raise ToolError(message) from None


def _add_topic_choices(schema: object, names: list[str]) -> None:
    if isinstance(schema, dict):
        if schema.pop(TOPIC_NAMES_SCHEMA_KEY, False):
            if names:
                schema["items"]["enum"] = names
            else:
                schema["maxItems"] = 0
        for value in schema.values():
            _add_topic_choices(value, names)
    elif isinstance(schema, list):
        for value in schema:
            _add_topic_choices(value, names)


class _TopicChoices(Middleware):
    def __init__(self, topics: TopicStore) -> None:
        self.topics = topics

    @override
    async def on_list_tools(
        self,
        context: MiddlewareContext[ListToolsRequest],
        call_next: CallNext[ListToolsRequest, Sequence[Tool]],
    ) -> Sequence[Tool]:
        tools = await call_next(context)
        names = [topic.name for topic in await _call(self.topics.catalog())]
        result = []
        for tool in tools:
            if tool.name in {"remember", "revise", "recall"}:
                parameters = deepcopy(tool.parameters)
                _add_topic_choices(parameters, names)
                tool = tool.model_copy(update={"parameters": parameters})
            result.append(tool)
        return result


def create_server(
    graph: LearningStore,
    *,
    auth: AuthProvider | None = None,
    actor_for_request: Callable[[], Actor | None] | None = None,
) -> FastMCP:
    """Serve every tool from one database driver, closed when the server stops."""
    database = graph.database
    if auth is not None and actor_for_request is None:
        raise ValueError("Provide an actor resolver for shared MCP.")

    def actor() -> Actor | None:
        if actor_for_request is None:
            return database.settings.local_actor
        resolved = actor_for_request()
        if resolved is None:
            raise ToolError("The request has no verified LoreGraph actor.")
        return resolved

    def actor_id() -> UUID | None:
        current = actor()
        return current.id if current else None

    module_store = ModuleStore(database)
    topic_store = TopicStore(database)
    proposals = ProposalStore(database, embedder=graph.embedder)
    consolidation = ConsolidationStore(database, embedder=graph.embedder)

    @asynccontextmanager
    async def close_database(_server: FastMCP) -> AsyncGenerator[None]:
        try:
            yield
        finally:
            await database.close()

    server = FastMCP(
        "LoreGraph",
        auth=auth,
        lifespan=close_database,
        instructions=(
            "Recall repository guidance before coding. Check applicability, limits, evidence, "
            "scope annotations, and unresolved conflicts. Use annotations(files) for omitted "
            "annotations. Remember explicit risks, implementation preferences, and conventions "
            "that would change what an agent chooses or checks on a future task. Skip requests "
            "that only specify one feature. Save an individual's preferences with audience personal; "
            "use shared for repository guidance. Preferences are readable by teammates and "
            "automatically recalled only for their creator. "
            "Use propose for inferred guidance or synthesis with "
            "existing evidence. Proposals and consolidation changes require review. Current user "
            "instructions take precedence over saved guidance."
        ),
    )
    server.add_middleware(_TopicChoices(topic_store))

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def recall(
        request: Annotated[
            RecallInput,
            Field(description="Task text, files, or topics to find guidance for."),
        ],
    ) -> str:
        """Describe the task and include known repository-relative files. Paths also select matching modules. Add relevant catalog topics as ranking hints. Use files alone to browse scoped guidance, or topics alone to browse a subject across scopes."""
        result = await _call(graph.recall(request, actor_id=actor_id()))
        return result.context_json()

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def inspect(learning_id: LearningId) -> Learning:
        """Read all revisions, evidence, scope, and replacement history for a learning."""
        return await _call(graph.inspect(learning_id))

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def remember(
        request: Annotated[
            RememberInput, Field(description="Guidance, scope, and evidence to save.")
        ],
    ) -> Learning:
        """Save an explicit rule, preference, or risk for future work. Optionally select existing topics from the schema. Use original evidence and a stable source ID. Identical retries return the existing learning with its current topics."""
        return await _call(graph.remember(request, actor=actor()))

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def revise(
        learning_id: LearningId,
        request: Annotated[
            ReviseInput,
            Field(
                description="Complete replacement guidance, scope, links, and citations."
            ),
        ],
    ) -> Learning:
        """Append complete replacement guidance, conditions, scope, links, and citations. Inspect first and supply expected_revision. Include prior citations that still apply. Topics are preserved unless topic_assignment is supplied."""
        return await _call(graph.revise(learning_id, request, actor=actor()))

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def retire(
        learning_id: LearningId,
        request: Annotated[
            RetireInput, Field(description="Inspected revision and retirement reason.")
        ],
    ) -> Learning:
        """Stop using guidance while preserving its history. Inspect first; supply expected_revision and the retirement reason."""
        return await _call(graph.retire(learning_id, request, actor=actor()))

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def modules() -> list[ModuleInput]:
        """List existing module names and path globs before choosing a module scope."""
        return await _call(module_store.list())

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def topics() -> list[Topic]:
        """List the repository's existing topics and what each one covers."""
        return await _call(topic_store.catalog())

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def learning_list(
        audience: Audience | None = None, creator: UUID | None = None
    ) -> list[ActiveLearning]:
        """List active shared learnings and your preferences with their scope. Use personal and a creator ID from actor_list to browse their preferences."""
        return await _call(
            graph.list_active(actor_id=actor_id(), audience=audience, creator=creator)
        )

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def actor_list() -> list[Actor]:
        """List recorded contributor and worker identities in this repository."""
        async with database.session() as session:
            return await session.execute_read(list_actors)

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def annotations(
        files: Annotated[
            list[str], Field(description="Repository-relative files to assess.")
        ],
        audience: Audience | None = None,
        creator: UUID | None = None,
    ) -> list[RecalledAnnotation]:
        """Inspect current file/module assessments with conditions and source revisions. Use the same audience and creator as recall."""
        return await _call(
            graph.annotations(
                tuple(files), actor_id=actor_id(), audience=audience, creator=creator
            )
        )

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def consolidation_scan(
        limit: Annotated[
            int,
            Field(ge=1, le=100, description="Maximum changed revisions to compare."),
        ] = 20,
    ) -> list[UUID]:
        """Queue comparisons within shared guidance and within your own preferences. No provider call or guidance changes."""
        return await _call(
            consolidation.scan(
                limit, audience=AudienceFilter(personal_creator=actor_id())
            )
        )

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def consolidation_list(
        status: Annotated[
            ReviewStatus | None,
            Field(
                description="Review state to list. Null lists every comparison, "
                "including queued, failed, and kept pairs."
            ),
        ] = ReviewStatus.PENDING,
    ) -> list[Consolidation]:
        """List consolidation work. Pending reviews include shared guidance and your preferences. Null lists all work."""
        audience = (
            AudienceFilter(personal_creator=actor_id())
            if status == ReviewStatus.PENDING
            else None
        )
        return await _call(consolidation.list(status, audience=audience))

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def consolidation_inspect(identifier: ConsolidationId) -> Consolidation:
        """Inspect both pinned revisions, all evidence, and the proposed decision."""
        return await _call(consolidation.inspect(identifier))

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def consolidation_edit(
        identifier: ConsolidationId,
        request: Annotated[
            ConsolidationEdit,
            Field(description="Inspected version and complete replacement decision."),
        ],
    ) -> Consolidation:
        """Edit a decision after inspecting its version; preserve evidence, conditions, annotations, and exceptions."""
        return await _call(consolidation.edit(identifier, request, actor=actor()))

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def consolidation_accept(
        identifier: ConsolidationId,
        request: Annotated[
            ReviewRequest,
            Field(description="Inspected version and the reason for this decision."),
        ],
    ) -> Consolidation:
        """Accept a reviewed decision atomically after checking both input revisions. Retirement removes only its named inputs from recall and preserves evidence. Conflicts flag both active claims."""
        return await _call(
            consolidation.review(identifier, request, accept=True, actor=actor())
        )

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def consolidation_dismiss(
        identifier: ConsolidationId,
        request: Annotated[
            ReviewRequest,
            Field(description="Inspected version and the reason for this decision."),
        ],
    ) -> Consolidation:
        """Dismiss a consolidation proposal without changing active guidance."""
        return await _call(
            consolidation.review(identifier, request, accept=False, actor=actor())
        )

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def propose(
        evidence: Annotated[
            EvidenceInput,
            Field(description="Correction to save for extraction, with its context."),
        ],
    ) -> ExtractionJob:
        """Save a correction and optional authored context for synthesis by the configured worker. Related evidence and guidance are retrieved before extraction. This queues work; it does not activate guidance. Use a stable source_id and retain original wording."""
        return await _call(proposals.enqueue(evidence, actor=actor()))

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def job_list(
        status: Annotated[
            JobStatus | None, Field(description="Filter by job state when supplied.")
        ] = None,
    ) -> list[ExtractionJob]:
        """List extraction jobs and their status."""
        return await _call(proposals.jobs(status))

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def job_inspect(
        job_id: Annotated[UUID, Field(description="ID of the saved extraction job.")],
    ) -> ExtractionJob:
        """Inspect the source and processing outcome of an extraction job."""
        return await _call(proposals.job(job_id))

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def proposal_list(
        status: Annotated[
            ReviewStatus | None,
            Field(description="Review state to list, or null for all."),
        ] = ReviewStatus.PENDING,
        job_id: Annotated[
            UUID | None, Field(description="Restrict proposals to this extraction job.")
        ] = None,
    ) -> list[Proposal]:
        """List extracted suggestions. Pending reviews include shared guidance and your preferences."""
        audience = (
            AudienceFilter(personal_creator=actor_id())
            if status == ReviewStatus.PENDING
            else None
        )
        return await _call(proposals.list(status, job_id, audience=audience))

    @server.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def proposal_inspect(proposal_id: ProposalId) -> Proposal:
        """Inspect source evidence, extracted content, edits, and review status."""
        return await _call(proposals.inspect(proposal_id))

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def proposal_edit(
        proposal_id: ProposalId,
        request: Annotated[
            ProposalEdit,
            Field(description="Inspected version and complete replacement content."),
        ],
    ) -> Proposal:
        """Edit a pending suggestion with inspected expected_version and complete content. Keep the quote verbatim from its evidence."""
        return await _call(proposals.edit(proposal_id, request, actor=actor()))

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def proposal_accept(
        proposal_id: ProposalId,
        request: Annotated[
            ReviewRequest,
            Field(description="Inspected version and the reason for this decision."),
        ],
    ) -> Proposal:
        """Accept reviewed creation, reinforcement, or revision atomically. Requires authorization and inspected expected_version. Check inference, applicability, sources, scope, and target revision. Target citations are inherited unless explicitly updated."""
        return await _call(proposals.accept(proposal_id, request, actor=actor()))

    @server.tool(annotations={"destructiveHint": False, "idempotentHint": True})
    async def proposal_dismiss(
        proposal_id: ProposalId,
        request: Annotated[
            ReviewRequest,
            Field(description="Inspected version and the reason for this decision."),
        ],
    ) -> Proposal:
        """Dismiss an unsupported or unhelpful proposal, retaining evidence and the review reason."""
        return await _call(proposals.dismiss(proposal_id, request, actor=actor()))

    return server


def main() -> None:
    from loregraph.auth.config import RemoteSettings
    from loregraph.operations import shared_proxy

    remote = RemoteSettings.load()
    server = (
        shared_proxy(remote)
        if remote.shared_url is not None
        else create_server(LearningStore(Database(Settings.load())))
    )
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
