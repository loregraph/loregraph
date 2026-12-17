"""HTML pages the server renders itself: sign-in, account, and error pages."""

from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from http import HTTPStatus
from pathlib import Path
from typing import Self

from fastapi import FastAPI, Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response

STYLESHEET = "/pages.css"
FAVICON = "/favicon.svg"
PAGE_ASSETS = (STYLESHEET, FAVICON)
UNEXPECTED = "LoreGraph hit an unexpected problem. Try again in a moment."

_EXPLORER_SCREENS = (
    ("", "Learnings"),
    ("?view=graph", "Graph"),
    ("?view=review", "Review queue"),
    ("?view=history", "History"),
)
_LOGO = """<svg class="logo" width="{size}" height="{size}" viewBox="0 0 26 26" fill="none" aria-hidden="true">
<g stroke="currentColor" stroke-width="1.6">
<path d="M6.8 9.1L12.2 5.9M15.5 7.2L20 17.8M7 12.8L17.8 19.5M5.5 14L5.1 19"/>
<circle cx="14" cy="5" r="2.6"/><circle cx="5.8" cy="11.4" r="2.6" fill="currentColor"/>
<circle cx="5" cy="21" r="2"/><circle cx="20.4" cy="20" r="3.1"/>
</g></svg>"""
_ALERT = """<svg class="alert" width="30" height="30" viewBox="0 0 24 24" fill="none" aria-hidden="true">
<circle cx="12" cy="12" r="9.25" stroke="currentColor" stroke-width="1.5"/>
<path d="M12 7.5v5.25" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"/>
<circle cx="12" cy="16.25" r="1.1" fill="currentColor"/>
</svg>"""
_PROBLEMS = {
    400: ("Check the request", "LoreGraph could not use the information it received."),
    401: ("Sign in to continue", "Sign in with your work account to open this page."),
    403: ("You don't have access", "Your account can't open this page."),
    404: ("Page not found", "The address may be mistyped, or the page has moved."),
    409: (
        "This changed while you were working",
        "Go back and reload the page to see the latest version.",
    ),
    422: ("Check the request", "Some of the information in this request is not valid."),
}
# Signing in and missing pages are routine; the other problems use the alert icon.
_ROUTINE = {401, 404, 405}


@dataclass(frozen=True)
class Site:
    """The URL prefix of one LoreGraph app and the pages it serves."""

    base: str = ""
    explorer: bool = False
    accounts: bool = False

    @classmethod
    def of(cls, request: Request) -> Self:
        state = request.app.state
        return cls(
            request.scope.get("root_path", ""),
            getattr(state, "explorer", False),
            getattr(state, "auth", None) is not None,
        )

    @property
    def account(self) -> str:
        return f"{self.base}/auth"

    @property
    def home(self) -> str | None:
        if self.explorer:
            return f"{self.base}/"
        return self.account if self.accounts else None


@dataclass(frozen=True)
class Action:
    label: str
    href: str
    primary: bool = False


def logo(size: int = 22) -> str:
    return _LOGO.format(size=size)


def actions(links: Sequence[Action]) -> str:
    buttons = "".join(
        f'<a class="button{" primary" if link.primary else ""}" '
        f'href="{escape(link.href)}">{escape(link.label)}</a>'
        for link in links
    )
    return f'<div class="actions">{buttons}</div>' if buttons else ""


def card(
    title: str, message: str, links: Sequence[Action], *, icon: str, footnote: str = ""
) -> str:
    """Build the centered card used by sign-in and error pages. Text is escaped here."""
    note = f'<p class="fine-print">{escape(footnote)}</p>' if footnote else ""
    return (
        f'<section class="card" aria-labelledby="page-title">{icon}'
        f'<h1 id="page-title">{escape(title)}</h1><p>{escape(message)}</p>'
        f"{actions(links)}{note}</section>"
    )


def _navigation(site: Site) -> str:
    links = [
        f'<a href="{escape(site.base)}/{query}">{label}</a>'
        for query, label in _EXPLORER_SCREENS
        if site.explorer
    ]
    links.append(
        f'<a class="nav-account" href="{escape(site.account)}" aria-current="page">Account</a>'
    )
    return f'<nav aria-label="Main navigation">{"".join(links)}</nav>'


def render_page(
    site: Site,
    title: str,
    content: str,
    *,
    status_code: int = 200,
    wide: bool = False,
    navigation: bool = False,
    form_targets: Sequence[str] = (),
) -> HTMLResponse:
    """Wrap trusted page HTML in the shared frame. Escape any user text in `content`.

    `form_targets` are extra CSP sources a form on the page may submit or redirect to.
    """
    base = escape(site.base)
    form_action = " ".join(("'self'", *form_targets))
    brand = escape(site.home or f"{site.base}/")
    return HTMLResponse(
        f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)} - LoreGraph</title>
  <link rel="icon" type="image/svg+xml" href="{base}{FAVICON}">
  <link rel="stylesheet" href="{base}{STYLESHEET}">
</head>
<body>
  <header class="masthead"><div class="masthead-inner">
    <a class="brand" href="{brand}">{logo()}LoreGraph</a>
    {_navigation(site) if navigation else ""}
  </div></header>
  <main class="{"wide" if wide else "centered"}">{content}</main>
</body>
</html>""",
        status_code=status_code,
        headers={
            "Cache-Control": "no-store",
            # Form submissions need an Origin header the service can validate.
            "Referrer-Policy": "same-origin",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'self'; img-src 'self'; "
                f"form-action {form_action}; base-uri 'none'; frame-ancestors 'none'"
            ),
        },
    )


def problem_page(
    site: Site,
    status_code: int,
    detail: str | None = None,
    *,
    links: Sequence[Action] | None = None,
    retry: str | None = None,
) -> HTMLResponse:
    """Explain an error in plain words, with a way back into LoreGraph."""
    if status_code in (502, 503, 504):
        title, message = "Temporarily unavailable", UNEXPECTED
    elif status_code >= 500:
        title, message = "Something went wrong", UNEXPECTED
    else:
        title, message = _PROBLEMS.get(
            404 if status_code == 405 else status_code, _PROBLEMS[400]
        )
    # Starlette fills an empty detail with the status phrase, which says less than our text.
    if detail and detail != HTTPStatus(status_code).phrase:
        message = detail
    if links is None:
        home = site.home
        if status_code == 401 and site.accounts:
            links = [Action("Sign in", site.account, primary=True)]
        else:
            links = [Action("Go to LoreGraph", home, primary=True)] if home else []
        if retry and status_code >= 500:
            links = [*links, Action("Try again", retry)]
    icon = logo(30) if status_code in _ROUTINE else _ALERT
    return render_page(
        site,
        title,
        card(title, message, links, icon=icon, footnote=f"Error {status_code}"),
        status_code=status_code,
    )


def wrong_host_page(site: Site, origin: str, path: str) -> HTMLResponse:
    address = origin + site.base
    return render_page(
        site,
        "Use the LoreGraph address",
        card(
            "Use the LoreGraph address",
            f"This LoreGraph server only answers at {address}. "
            "Update the bookmark or link you used.",
            [Action(f"Open {address}", origin + path, primary=True)],
            icon=logo(30),
            footnote="Error 400",
        ),
        status_code=400,
    )


def wants_page(request: Request) -> bool:
    """Tell browser navigation apart from API, MCP, and asset requests."""
    path = request.url.path.removeprefix(request.scope.get("root_path", ""))
    return not path.startswith(
        ("/api/", "/mcp")
    ) and "text/html" in request.headers.get("accept", "")


def _retry(request: Request) -> str | None:
    if request.method != "GET":
        return None
    return request.url.path + (f"?{request.url.query}" if request.url.query else "")


async def _http_error(request: Request, error: Exception) -> Response:
    if not isinstance(error, HTTPException):
        raise error
    if wants_page(request):
        return problem_page(
            Site.of(request),
            error.status_code,
            str(error.detail),
            retry=_retry(request),
        )
    return await http_exception_handler(request, error)


async def _invalid_request(request: Request, error: Exception) -> Response:
    if not isinstance(error, RequestValidationError):
        raise error
    if wants_page(request):
        return problem_page(Site.of(request), 422)
    return await request_validation_exception_handler(request, error)


async def _unexpected(request: Request, _error: Exception) -> Response:
    if wants_page(request):
        return problem_page(Site.of(request), 500, retry=_retry(request))
    return JSONResponse({"detail": UNEXPECTED}, status_code=500)


def mount_pages(app: FastAPI) -> None:
    """Serve the page stylesheet and favicon, and show browsers HTML error pages."""
    folder = Path(__file__).parent

    @app.get(STYLESHEET, include_in_schema=False)
    async def stylesheet() -> FileResponse:
        return FileResponse(folder / "style.css", media_type="text/css")

    @app.get(FAVICON, include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(folder / "favicon.svg", media_type="image/svg+xml")

    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(Exception, _unexpected)
