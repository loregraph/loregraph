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
from loregraph.auth.oauth import LoreGraphOAuth
from loregraph.auth.routes import browser_actor, mount_sign_in, verified_mcp_actor
from loregraph.auth.store import AuthStore
from loregraph.errors import LearningError
from loregraph.explorer import (
    create_explorer_router,
    explorer_error,
    mount_explorer_assets,
)
from loregraph.learnings.store import LearningStore
from loregraph.pages import PAGE_ASSETS, Site, mount_pages, wants_page, wrong_host_page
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
    mount_pages(app)

    @app.get("/projects/{name}")
    async def project_home(name: str) -> RedirectResponse:
        if name not in projects:
            raise HTTPException(404)
        # A relative redirect keeps the browser on HTTPS behind the loopback proxy.
        return RedirectResponse(f"/projects/{name}/")

    for name, project in projects.items():
        # OAuth clients look for discovery documents at the root of the host.
        app.router.routes.extend(project.state.oauth.discovery_routes())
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
    oauth = (
        LoreGraphOAuth(
            auth,
            mcp_url=f"{public_origin}{prefix}/mcp",
            connect_url=f"{public_origin}{prefix}/auth/connect",
        )
        if auth
        else None
    )
    mcp = (
        create_server(graph, auth=oauth, actor_for_request=verified_mcp_actor).http_app(
            path="/",
            stateless_http=True,
            json_response=True,
            allowed_hosts=[host],
            allowed_origins=[public_origin],
        )
        if oauth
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
    mount_pages(app)
    app.state.database = database
    app.state.public_origin = public_origin
    app.state.auth = auth
    app.state.oauth = oauth
    app.state.explorer = explorer_dist is not None
    page_assets = {prefix + path for path in PAGE_ASSETS}

    @app.middleware("http")
    async def check_host(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.headers.get("host") != host:
            # The pages below still need their stylesheet from the address the browser used.
            if request.method == "GET" and request.url.path in page_assets:
                return await call_next(request)
            if wants_page(request):
                query = f"?{request.url.query}" if request.url.query else ""
                return wrong_host_page(
                    Site.of(request), public_origin, request.url.path + query
                )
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

    if sign_in and auth and oauth and mcp:
        mount_sign_in(
            app,
            auth,
            oauth,
            sign_in,
            project=project,
            explorer=explorer_dist is not None,
        )
        if project is None:
            app.router.routes.extend(oauth.discovery_routes())
        app.mount("/mcp", mcp)
    return app
