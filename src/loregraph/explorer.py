"""Learning explorer routes shared by the local and signed-in web app."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from loregraph.actors import Actor, list_actors
from loregraph.auth.routes import browser_actor
from loregraph.consolidation.models import (
    Consolidation,
    ConsolidationDecision,
    ConsolidationEdit,
    ConsolidationHistoryPage,
    HistoryOutcome,
)
from loregraph.consolidation.store import ConsolidationStore
from loregraph.db import Database
from loregraph.errors import LearningConflict, LearningForbidden, LearningNotFound
from loregraph.explorer_queries import (
    GraphNetwork,
    GraphPage,
    GraphQuery,
    LearningFilters,
    LearningPage,
    NodeKind,
    browse,
    graph_network,
    graph_page,
    query_graph,
)
from loregraph.learnings.models import (
    Audience,
    Learning,
    ModuleInput,
    Topic,
    TopicAssignment,
)
from loregraph.learnings.scopes import ModuleStore
from loregraph.learnings.store import LearningStore
from loregraph.learnings.topics import TopicStore
from loregraph.proposals.models import (
    Proposal,
    ProposalContent,
    ProposalEdit,
)
from loregraph.proposals.store import ProposalStore
from loregraph.reviews import ReviewRequest, ReviewStatus


class ReviewKind(StrEnum):
    PROPOSAL = "proposal"
    CONSOLIDATION = "consolidation"


class ReviewSummary(BaseModel):
    id: UUID
    audience: Audience
    kind: ReviewKind
    action: str
    guidance: str


class ReviewPage(BaseModel):
    items: list[ReviewSummary]
    next_offset: int | None = Field(description="Offset for the next page, if any.")


_REVIEW_SIZE = 25
BrowserActor = Annotated[Actor | None, Depends(browser_actor)]


async def _pending(
    database: Database, learning_id: UUID | None, offset: int, actor: Actor | None
) -> ReviewPage:
    # Old and new proposals store their optional target in a compact JSON object.
    # Match the target field and full UUID before taking a page of results.
    target = f'"target":{{"learning_id":"{learning_id}",' if learning_id else None
    async with database.session() as session:
        rows = await (
            await session.run(
                """
                CALL () {
                    MATCH (p:Proposal {status: $pending})
                    WHERE ($target IS NULL OR p.payload CONTAINS $target)
                      AND (coalesce(p.audience, 'shared') = 'shared' OR p.submitted_by = $actor)
                    RETURN p.id AS id, $proposal AS kind, p.payload AS content,
                           p.created_at AS created, null AS fallback, coalesce(p.audience, 'shared') AS audience
                    UNION ALL
                    MATCH (c:Consolidation {review_status: $pending})-[:COMPARES]->(r:SearchableRevision)
                          <-[:HAS_REVISION]-(l:Learning)
                    WHERE (coalesce(l.audience, 'shared') = 'shared' OR l.created_by = $actor)
                      AND ($learning_id IS NULL OR EXISTS {
                        (c)-[:COMPARES]->(:LearningRevision)<-[:HAS_REVISION]-(:Learning {id: $learning_id})
                    })
                    WITH c, min(r.guidance) AS fallback, count(r) AS current_inputs, coalesce(l.audience, 'shared') AS audience
                    WHERE current_inputs = 2
                    RETURN c.id AS id, $consolidation AS kind, c.decision AS content,
                           c.created_at AS created, fallback, audience
                }
                RETURN id, kind, content, fallback, audience ORDER BY created, id
                SKIP $offset LIMIT $limit
                """,
                target=target,
                actor=str(actor.id) if actor else None,
                learning_id=str(learning_id) if learning_id else None,
                pending=ReviewStatus.PENDING.value,
                proposal=ReviewKind.PROPOSAL.value,
                consolidation=ReviewKind.CONSOLIDATION.value,
                offset=offset,
                limit=_REVIEW_SIZE + 1,
            )
        ).data()
    reviews = []
    for row in rows[:_REVIEW_SIZE]:
        if row["kind"] == ReviewKind.PROPOSAL:
            proposal = ProposalContent.model_validate_json(row["content"])
            guidance = proposal.guidance
            action = proposal.action.value
        else:
            decision = ConsolidationDecision.model_validate_json(row["content"])
            guidance = (
                decision.content.guidance
                if decision.content
                else row["fallback"] or decision.reason
            )
            action = decision.action.value
        reviews.append(
            ReviewSummary(
                id=row["id"],
                kind=row["kind"],
                action=action,
                guidance=guidance,
                audience=row["audience"],
            )
        )
    return ReviewPage(
        items=reviews,
        next_offset=offset + _REVIEW_SIZE if len(rows) > _REVIEW_SIZE else None,
    )


def create_explorer_router(
    learnings: LearningStore, *, allow_cypher: bool
) -> APIRouter:
    router = APIRouter(prefix="/api/explorer", dependencies=[Depends(browser_actor)])
    database = learnings.database
    proposals = ProposalStore(database, embedder=learnings.embedder)
    consolidations = ConsolidationStore(database, embedder=learnings.embedder)
    topic_store = TopicStore(database)

    @router.get("/learnings")
    async def learning_list(
        filters: Annotated[LearningFilters, Query()], actor: BrowserActor
    ) -> LearningPage:
        return await browse(database, filters, actor_id=actor.id if actor else None)

    @router.get("/learnings/{identifier}")
    async def learning_detail(identifier: UUID) -> Learning:
        return await learnings.inspect(identifier)

    @router.get("/topics")
    async def topics() -> list[Topic]:
        return await topic_store.catalog()

    @router.put("/learnings/{identifier}/topics")
    async def assign_topics(
        identifier: UUID, assignment: TopicAssignment, actor: BrowserActor
    ) -> list[Topic]:
        return await learnings.assign_topics(identifier, assignment, actor=actor)

    @router.get("/actors")
    async def actors() -> list[Actor]:
        async with database.session() as session:
            return await session.execute_read(list_actors)

    @router.get("/modules")
    async def modules() -> list[ModuleInput]:
        return await ModuleStore(database).list()

    @router.get("/graph/network")
    async def network() -> GraphNetwork:
        return await graph_network(database)

    if allow_cypher:

        @router.post("/graph/query")
        async def cypher(query: GraphQuery) -> GraphNetwork:
            return await query_graph(database, query)

    @router.get("/graph")
    async def graph(
        kind: NodeKind,
        identifier: Annotated[str, Query(max_length=1024)],
        revision: Annotated[int | None, Query(ge=1)] = None,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> GraphPage:
        if kind == NodeKind.REVISION and not revision:
            raise HTTPException(422, "Specify a pinned revision.")
        return await graph_page(
            database, kind=kind, identifier=identifier, revision=revision, offset=offset
        )

    @router.get("/reviews")
    async def pending(
        actor: BrowserActor,
        learning_id: UUID | None = None,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> ReviewPage:
        return await _pending(database, learning_id, offset, actor)

    @router.get("/history")
    async def history(
        outcome: HistoryOutcome = HistoryOutcome.AUTOMATIC_KEEP,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> ConsolidationHistoryPage:
        return await consolidations.history(outcome, offset)

    @router.get("/proposals/{identifier}")
    async def proposal(identifier: UUID) -> Proposal:
        return await proposals.inspect(identifier)

    @router.get("/consolidations/{identifier}")
    async def consolidation(identifier: UUID) -> Consolidation:
        return await consolidations.inspect(identifier)

    @router.put("/proposals/{identifier}")
    async def edit_proposal(
        identifier: UUID, edit: ProposalEdit, actor: BrowserActor
    ) -> Proposal:
        return await proposals.edit(identifier, edit, actor=actor)

    @router.put("/consolidations/{identifier}")
    async def edit_consolidation(
        identifier: UUID, edit: ConsolidationEdit, actor: BrowserActor
    ) -> Consolidation:
        return await consolidations.edit(identifier, edit, actor=actor)

    @router.post("/proposals/{identifier}/decision")
    async def review_proposal(
        identifier: UUID, review: ReviewRequest, accept: bool, actor: BrowserActor
    ) -> Proposal:
        operation = proposals.accept if accept else proposals.dismiss
        return await operation(identifier, review, actor=actor)

    @router.post("/consolidations/{identifier}/decision")
    async def review_consolidation(
        identifier: UUID, review: ReviewRequest, accept: bool, actor: BrowserActor
    ) -> Consolidation:
        return await consolidations.review(
            identifier, review, accept=accept, actor=actor
        )

    return router


def mount_explorer_assets(app: FastAPI, dist: Path) -> None:
    app.mount("/assets", StaticFiles(directory=dist / "assets"))

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store"})


async def explorer_error(_request: Request, error: Exception) -> JSONResponse:
    code = 400
    if isinstance(error, LearningConflict):
        code = 409
    elif isinstance(error, LearningForbidden):
        code = 403
    elif isinstance(error, LearningNotFound):
        code = 404
    return JSONResponse({"detail": str(error)}, status_code=code)
