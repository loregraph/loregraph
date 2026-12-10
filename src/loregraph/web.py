"""Serve repository graphs locally or under project-specific URLs on one host."""

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import AsyncExitStack, aclosing, asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from loregraph.actors import Actor
from loregraph.auth.config import AuthSettings
from loregraph.auth.routes import (
    PersonalTokens,
    browser_actor,
    mount_sign_in,
    verified_mcp_actor,
)
from loregraph.auth.store import AuthStore
from loregraph.errors import LearningError
from loregraph.explorer import (
    create_explorer_router,
    explorer_error,
    mount_explorer_assets,
)
from loregraph.learnings.store import LearningStore
from loregraph.server import create_server


def create_project_app(
    graphs: dict[str, LearningStore],
    *,
    sign_in: AuthSettings,
    explorer_dist: Path | None = None,
) -> FastAPI:
    projects = {
        name: create_web_app(
            graph, sign_in=sign_in, explorer_dist=explorer_dist, project=name
        )
        for name, graph in graphs.items()
    }

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        # A startup failure in one app is a normal shutdown for the others.
        async with aclosing(AsyncExitStack()) as stack:
            owners: dict[str, str] = {}
            for name, project in projects.items():
                await stack.enter_async_context(
                    project.router.lifespan_context(project)
                )
                identity = await graphs[name].database.identity()
                if identity in owners:
                    raise ValueError(
                        f"Projects {owners[identity]} and {name} use the same Neo4j database."
                    )
                owners[identity] = name
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/projects/{name}")
    async def project_home(name: str) -> RedirectResponse:
        if name not in projects:
            raise HTTPException(404)
        # A relative redirect keeps the browser on HTTPS behind the loopback proxy.
        return RedirectResponse(f"/projects/{name}/")

    for name, project in projects.items():
        app.mount(f"/projects/{name}", project)
    return app


def create_web_app(
    graph: LearningStore,
    *,
    port: int = 8000,
    sign_in: AuthSettings | None = None,
    explorer_dist: Path | None = None,
    project: str | None = None,
) -> FastAPI:
    database = graph.database
    public_origin = sign_in.public_origin if sign_in else f"http://127.0.0.1:{port}"
    if not sign_in and port == 80:
        public_origin = "http://127.0.0.1"
    host = urlsplit(public_origin).netloc
    auth = AuthStore(database) if sign_in else None
    prefix = f"/projects/{project}" if project else ""
    mcp = (
        create_server(
            graph, auth=PersonalTokens(auth), actor_for_request=verified_mcp_actor
        ).http_app(
            path="/",
            stateless_http=True,
            json_response=True,
            allowed_hosts=[host],
            allowed_origins=[public_origin],
        )
        if auth
        else None
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        async with database:
            await database.connect()
            if mcp is None:
                yield
            else:
                async with mcp.lifespan(mcp):
                    yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_exception_handler(LearningError, explorer_error)
    app.include_router(create_explorer_router(graph, allow_cypher=sign_in is None))
    if explorer_dist is not None:
        mount_explorer_assets(app, explorer_dist)
    app.state.database = database
    app.state.public_origin = public_origin
    app.state.auth = auth

    @app.middleware("http")
    async def check_host(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.headers.get("host") != host:
            return JSONResponse(
                {"detail": "Use the configured LoreGraph URL."}, status_code=400
            )
        response = await call_next(request)
        if request.url.path.startswith((f"{prefix}/api/", f"{prefix}/auth")):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.get("/api/me")
    async def me(
        actor: Annotated[Actor | None, Depends(browser_actor)],
    ) -> Actor | None:
        return actor

    if sign_in and auth and mcp:
        mount_sign_in(
            app, auth, sign_in, project=project, explorer=explorer_dist is not None
        )
        app.mount("/mcp", mcp)
    return app
