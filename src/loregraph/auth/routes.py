"""Browser sign-in, personal tokens, and approval of OAuth connections."""

import json
import re
from collections.abc import Callable, Coroutine, Mapping
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Annotated, Any
from urllib.parse import urlsplit
from uuid import UUID

from authlib.integrations.base_client import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.routing import APIRoute
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token
from httpx2 import HTTPError
from joserfc.errors import JoseError
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import HTMLResponse, RedirectResponse

from loregraph.actors import Actor
from loregraph.auth.config import AuthSettings
from loregraph.auth.oauth import Connection, ConnectionRequest, LoreGraphOAuth
from loregraph.auth.store import (
    BROWSER_TTL,
    PERSONAL_TTL,
    AuthStore,
    CredentialKind,
    PersonalToken,
)
from loregraph.pages import (
    Action,
    Site,
    actions,
    card,
    logo,
    problem_page,
    render_page,
)

BROWSER_COOKIE = "loregraph_session"
TOKEN_NAME_MAX_LENGTH = 80
NEW_TOKEN = "new_personal_token"
TOKEN_LIFETIMES: dict[str, tuple[str, timedelta | None]] = {
    "30": ("30 days", timedelta(days=30)),
    "90": ("90 days", PERSONAL_TTL),
    "365": ("1 year", timedelta(days=365)),
    "never": ("No expiration", None),
}
DEFAULT_LIFETIME = "90"
EXPIRY_WARNING = timedelta(days=14)
CONNECT = "connect_request"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_CSP_HOST = re.compile(r"[A-Za-z0-9.-]+")
_CSP_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*")
_REQUEST_GONE = (
    "This connection request expired or was already answered. "
    "Start connecting again from your agent."
)


def verified_mcp_actor() -> Actor:
    access = get_access_token()
    if access is None or "actor" not in access.claims:
        raise ToolError(
            "This shared service requires OAuth or a LoreGraph personal token."
        )
    return Actor.model_validate(access.claims["actor"])


async def browser_actor(request: Request) -> Actor | None:
    """Resolve the browser actor and check the origin on state changes."""
    if (
        request.method not in ("GET", "HEAD", "OPTIONS")
        and request.headers.get("origin") != request.app.state.public_origin
    ):
        raise HTTPException(403, "Submit this operation from the LoreGraph page.")
    auth: AuthStore | None = request.app.state.auth
    if auth is None:
        return request.app.state.database.settings.local_actor
    actor = await auth.resolve(
        request.cookies.get(request.app.state.browser_cookie, ""),
        CredentialKind.BROWSER,
    )
    if actor is None:
        raise HTTPException(401, "Sign in to LoreGraph first.")
    return actor


async def _signed_in(
    actor: Annotated[Actor | None, Depends(browser_actor)],
) -> Actor:
    if actor is None:
        raise HTTPException(401, "Sign in to LoreGraph first.")
    return actor


SignedIn = Annotated[Actor, Depends(_signed_in)]


async def _identify_claims(
    store: AuthStore, config: AuthSettings, claims: Mapping[str, Any]
) -> Actor | None:
    subject, email = claims.get("sub"), claims.get("email")
    if (
        claims.get("iss") != config.oidc_issuer
        or not isinstance(subject, str)
        or not 1 <= len(subject) <= 255
        or not isinstance(email, str)
        or "@" not in email
        or claims.get("email_verified") is not True
        or (config.oidc_hosted_domain and claims.get("hd") != config.oidc_hosted_domain)
    ):
        return None
    name = claims.get("name")
    return await store.identify(
        json.dumps([config.oidc_issuer, subject]),
        email,
        ((name.strip() if isinstance(name, str) else "") or email)[:100],
    )


_NOTICES = {
    "signed-out": ("success", "You signed out of LoreGraph."),
    "token-renamed": ("success", "Token renamed."),
    "token-revoked": (
        "success",
        "Token revoked. Agents that use it can no longer connect.",
    ),
    "token-shown": (
        "warning",
        "LoreGraph shows each token only once. If you didn't copy it, "
        "revoke it and create a new one.",
    ),
    "app-disconnected": (
        "success",
        "App disconnected. It can no longer use LoreGraph as you.",
    ),
}


def _notice(request: Request) -> str:
    notice = _NOTICES.get(request.query_params.get("notice", ""))
    if notice is None:
        return ""
    tone, text = notice
    return f'<p class="notice {tone}" role="status">{text}</p>'


def _date(value: datetime) -> str:
    return f"{value:%b} {value.day}, {value.year}"


class _AuthPageRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def respond(request: Request) -> Response:
            try:
                return await handler(request)
            except HTTPException as exc:
                site = Site.of(request)
                signed_in = request.cookies.get(request.app.state.browser_cookie)
                label = "Back to your account" if signed_in else "Back to sign in"
                return problem_page(
                    site,
                    exc.status_code,
                    str(exc.detail),
                    links=[Action(label, site.account, primary=True)],
                )

        return respond


async def _token_form(request: Request) -> tuple[str, str]:
    """Read a token's name and lifetime choice from a submitted form."""
    async with request.form(max_files=0, max_fields=2) as form:
        name, lifetime = form.get("name", ""), form.get("expires", DEFAULT_LIFETIME)
    if not isinstance(name, str) or len(name.strip()) > TOKEN_NAME_MAX_LENGTH:
        raise HTTPException(
            400, f"Enter a token name of up to {TOKEN_NAME_MAX_LENGTH} characters."
        )
    if not isinstance(lifetime, str) or lifetime not in TOKEN_LIFETIMES:
        raise HTTPException(400, "Choose when the token expires.")
    return name.strip(), lifetime


def _connection(mcp_url: str, sign_in: str) -> str:
    return (
        '<dl class="facts">'
        f"<dt>Server URL</dt><dd><code>{mcp_url}</code></dd>"
        "<dt>Transport</dt><dd>Streamable HTTP</dd>"
        f"<dt>Sign-in</dt><dd>{sign_in}</dd></dl>"
    )


def _agent_steps(mcp_url: str) -> str:
    """Setup steps for each supported agent, as collapsible sections."""
    agents = (
        (
            "Claude Code",
            "claude",
            "Add the server, then run <code>/mcp</code> inside Claude Code, choose "
            "<code>loregraph</code> and select Authenticate.",
            f"claude mcp add --transport http loregraph {mcp_url}",
            "With a personal token, skip the browser step and add "
            '<code>--header "Authorization: Bearer $LOREGRAPH_TOKEN"</code> '
            "to that command.",
        ),
        (
            "Codex",
            "codex",
            "Add the server, then sign in. Codex opens your browser.",
            f"codex mcp add loregraph --url {mcp_url}\ncodex mcp login loregraph",
            "With a personal token, set <code>LOREGRAPH_TOKEN</code> and add "
            '<code>bearer_token_env_var = "LOREGRAPH_TOKEN"</code> to '
            "<code>[mcp_servers.loregraph]</code> in <code>~/.codex/config.toml</code> "
            "instead of signing in.",
        ),
        (
            "OpenCode",
            "opencode",
            "Add this to <code>opencode.json</code>, then run "
            "<code>opencode mcp auth loregraph</code> to sign in in your browser.",
            '{\n  "mcp": {\n    "loregraph": {\n      "type": "remote",\n'
            f'      "url": "{mcp_url}"\n    }}\n  }}\n}}',
            "With a personal token, add "
            '<code>"headers": { "Authorization": "Bearer {env:LOREGRAPH_TOKEN}" }</code> '
            "next to <code>url</code> and skip the sign-in command.",
        ),
    )
    return "".join(
        f'<details class="agent"{" open" if index == 0 else ""}>'
        f"<summary>{name}</summary><p>{steps}</p>"
        f'<pre><code>{command}</code></pre><p class="hint">{token}</p>'
        "<p>Once connected, run this on your machine with the LoreGraph CLI to "
        "install the skill and add a reminder to your global instructions to "
        "recall guidance before coding or reviewing:</p>"
        f"<pre><code>loregraph setup-agent {agent}</code></pre>"
        '<p class="hint">From a LoreGraph checkout, prefix the command with '
        "<code>uv run</code>. Add <code>--dry-run</code> to preview changes.</p></details>"
        for index, (name, agent, steps, command, token) in enumerate(agents)
    )


def _bearer(token: str) -> str:
    return f"<code>Authorization: Bearer {token}</code>"


def _token_dates(token: PersonalToken, now: datetime) -> str:
    dates = []
    if token.created_at:
        dates.append(f"<li>Created {_date(token.created_at)}</li>")
    if token.last_used_at:
        dates.append(f"<li>Last used {_date(token.last_used_at)}</li>")
    elif token.created_at:
        dates.append("<li>Not used yet</li>")
    if token.expires_at is None:
        dates.append("<li>Never expires</li>")
    elif token.expires_at - now < EXPIRY_WARNING:
        dates.append(f'<li class="expiring">Expires {_date(token.expires_at)}</li>')
    else:
        dates.append(f"<li>Expires {_date(token.expires_at)}</li>")
    return f'<ul class="token-dates">{"".join(dates)}</ul>'


def _token_row(account_url: str, token: PersonalToken, now: datetime) -> str:
    token_url = f"{account_url}/token/{token.id}"
    name = escape(token.name or "Unnamed token")
    preview = (
        f"<code>{escape(token.prefix)}••••••</code>"
        if token.prefix
        else '<span class="muted">Prefix unavailable</span>'
    )
    # Named details elements close each other, so one token menu is open at a time.
    return (
        f'<li><div class="token-identity"><strong>{name}</strong>{preview}'
        f"{_token_dates(token, now)}</div>"
        '<div class="token-actions">'
        '<details class="menu" name="token-menu"><summary>Rename</summary>'
        f'<form class="popover" method="post" action="{token_url}/rename">'
        f'<label for="rename-{token.id}">New name</label>'
        f'<input id="rename-{token.id}" name="name" maxlength="{TOKEN_NAME_MAX_LENGTH}" '
        f'value="{escape(token.name or "")}" required>'
        '<div class="actions"><button class="primary">Save name</button></div></form>'
        "</details>"
        '<details class="menu" name="token-menu"><summary>Revoke</summary>'
        f'<form class="popover" method="post" action="{token_url}/revoke">'
        "<p>Agents that use this token stop working right away.</p>"
        '<div class="actions">'
        f'<button class="danger" aria-label="Revoke token {name}">Revoke token</button>'
        "</div></form></details></div></li>"
    )


def _app_row(account_url: str, app: Connection) -> str:
    name = escape(app.client_name)
    used = (
        f"Last used {_date(app.last_used_at)}" if app.last_used_at else "Not used yet"
    )
    return (
        f'<li><div class="token-identity"><strong>{name}</strong>'
        f'<ul class="token-dates"><li>Connected {_date(app.created_at)}</li>'
        f"<li>{used}</li></ul></div>"
        '<div class="token-actions">'
        '<details class="menu" name="token-menu"><summary>Disconnect</summary>'
        f'<form class="popover" method="post" '
        f'action="{account_url}/apps/{app.id}/disconnect">'
        "<p>The app stops working right away. You can connect it again later.</p>"
        '<div class="actions">'
        f'<button class="danger" aria-label="Disconnect {name}">Disconnect app</button>'
        "</div></form></details></div></li>"
    )


def _destination(redirect_uri: str) -> tuple[str, bool, str | None]:
    """Describe where an approval sends the browser.

    Returns the address to show, whether it stays on this computer, and the CSP
    source that lets the consent form redirect there.
    """
    parts = urlsplit(redirect_uri)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    web = parts.scheme in ("http", "https")
    local = parts.scheme == "http" and host in LOOPBACK_HOSTS
    # The host alone, so user info such as https://trusted.example@other.example
    # can't disguise where the browser goes.
    shown = (f"[{host}]" if ":" in host else host) + port if web else redirect_uri
    if not _CSP_SCHEME.fullmatch(parts.scheme):
        return shown, local, None
    if web and _CSP_HOST.fullmatch(host):
        return shown, local, f"{parts.scheme}://{host}{port}"
    return shown, local, f"{parts.scheme}:"


def _consent_page(site: Site, actor: Actor, request: ConnectionRequest) -> HTMLResponse:
    client = escape(request.client_name)
    shown, local, form_target = _destination(request.redirect_uri)
    caution = (
        ""
        if local
        else '<p class="notice warning">Only connect if you started this from '
        f"<strong>{escape(shown)}</strong>. Anyone can register an app with any name."
        "</p>"
    )
    return render_page(
        site,
        "Connect an app",
        f'<section class="card" aria-labelledby="page-title">{logo(36)}'
        f'<h1 id="page-title">Connect {client}?</h1>'
        f"<p>{client} will read and save learnings in this repository as "
        f"<strong>{escape(actor.name)}</strong>.</p>"
        '<dl class="facts"><dt>Returns to</dt>'
        f"<dd><code>{escape(shown)}</code></dd></dl>"
        + caution
        + f'<form class="actions" method="post" '
        f'action="{escape(site.account)}/connect/{request.id}">'
        '<button name="decision" value="deny">Cancel</button>'
        '<button class="primary" name="decision" value="allow">Connect</button>'
        "</form>"
        '<p class="fine-print">You can disconnect it at any time from your account.</p>'
        "</section>",
        form_targets=[form_target] if form_target else [],
    )


def _sign_in_page(site: Site, notice: str) -> HTMLResponse:
    purpose = (
        "browse and review this repository's learnings"
        if site.explorer
        else "create personal tokens for your agents"
    )
    return render_page(
        site,
        "Sign in",
        f'<section class="card" aria-labelledby="page-title">{notice}{logo(36)}'
        '<h1 id="page-title">Sign in to LoreGraph</h1>'
        f"<p>Use the work account you were invited with to {purpose}.</p>"
        + actions(
            [Action("Sign in with your work account", f"{site.account}/login", True)]
        )
        + '<p class="fine-print">Need access? Ask the person who runs LoreGraph '
        "to invite your work email.</p></section>",
    )


def _lifetime_options() -> str:
    return "".join(
        f'<option value="{value}"{" selected" if value == DEFAULT_LIFETIME else ""}>'
        f"{label}</option>"
        for value, (label, _) in TOKEN_LIFETIMES.items()
    )


def _account_page(
    site: Site,
    actor: Actor,
    email: str | None,
    apps: list[Connection],
    tokens: list[PersonalToken],
    mcp_url: str,
    notice: str,
) -> HTMLResponse:
    account_url = escape(site.account)
    now = datetime.now(UTC)
    rows = "".join(_token_row(account_url, token, now) for token in tokens)
    identity = escape(email) if email else "Signed in with your work account."
    connected = (
        '<ul class="token-list">'
        + "".join(_app_row(account_url, app) for app in apps)
        + "</ul>"
        if apps
        else '<div class="empty"><strong>No connected apps</strong>'
        "<p>Apps you approve in the browser appear here.</p></div>"
    )

    listing = (
        f'<ul class="token-list">{rows}</ul>'
        if tokens
        else '<div class="empty"><strong>No personal tokens yet</strong>'
        "<p>Create one for each agent that should connect to this repository.</p></div>"
    )
    return render_page(
        site,
        "Account",
        '<div class="page-title"><h1>Account</h1></div>'
        + notice
        + '<section class="panel profile" aria-label="Signed-in account">'
        f"<div><h2>{escape(actor.name)}</h2><p>{identity}</p></div>"
        f'<form method="post" action="{account_url}/logout"><button>Sign out</button></form>'
        "</section>"
        '<section class="panel" aria-labelledby="connect-heading">'
        '<h2 id="connect-heading">Connect an agent</h2>'
        "<p>Add LoreGraph to your agent as a remote MCP server. When the agent "
        "connects, it opens your browser so you can approve it. Agents that can't "
        "do this can send a personal token instead.</p>"
        + _connection(
            mcp_url,
            "Approve in your browser (OAuth), or send "
            + _bearer("&lt;personal token&gt;"),
        )
        + _agent_steps(mcp_url)
        + "</section>"
        '<section class="panel" aria-labelledby="apps-heading">'
        '<h2 id="apps-heading">Connected apps</h2>'
        "<p>These apps read and save learnings as you. "
        "Disconnect an app when you no longer use it.</p>" + connected + "</section>"
        '<section class="panel" aria-labelledby="tokens-heading">'
        '<h2 id="tokens-heading">Personal tokens</h2>'
        "<p>Agents use a personal token to read and save learnings as you. "
        "Revoke a token when an agent no longer needs it.</p>"
        + listing
        + f'<form class="create-token" method="post" action="{account_url}/token">'
        '<div class="token-fields"><div class="field">'
        '<label for="token-name">Token name <span class="optional">(optional)</span></label>'
        f'<input id="token-name" name="name" placeholder="Codex on laptop" '
        f'maxlength="{TOKEN_NAME_MAX_LENGTH}"></div>'
        '<div class="field"><label for="token-expires">Expires after</label>'
        f'<select id="token-expires" name="expires">{_lifetime_options()}</select></div>'
        '<button class="primary">Create token</button></div>'
        '<p class="hint">Name it after the agent and machine that will use it.</p>'
        "</form></section>",
        wide=True,
        navigation=True,
    )


def _token_page(
    site: Site, secret: str, name: str, expires_at: datetime | None, mcp_url: str
) -> HTMLResponse:
    expiry = (
        f"It expires on {_date(expires_at)}."
        if expires_at
        else "It doesn't expire, so revoke it when an agent no longer needs it."
    )
    return render_page(
        site,
        "New personal token",
        '<div class="page-title"><h1>Copy your new token</h1></div>'
        '<section class="panel">'
        '<p class="notice warning">LoreGraph shows this token only once. Copy it into '
        "your agent's settings or a password manager before you leave this page.</p>"
        f'<div class="secret"><span class="secret-label">{escape(name or "Personal token")}</span>'
        f'<code id="personal-token">{escape(secret)}</code>'
        f'<span class="hint">Click the token to select all of it. {expiry}</span></div>'
        "<h2>Connect your agent</h2>"
        + _connection(mcp_url, "Send " + _bearer("&lt;this token&gt;"))
        + actions([Action("Done", site.account, primary=True)])
        + "</section>",
        wide=True,
        navigation=True,
    )


def mount_sign_in(
    app: FastAPI,
    auth: AuthStore,
    oauth: LoreGraphOAuth,
    config: AuthSettings,
    *,
    project: str | None = None,
    explorer: bool = False,
) -> None:
    secure = config.public_origin.startswith("https://")
    prefix = f"/projects/{project}" if project else ""
    site = Site(prefix, explorer=explorer, accounts=True)
    account_url = site.account
    mcp_url = escape(f"{config.public_origin}{prefix}/mcp/")
    suffix = f"_{project}" if project else ""
    cookie = BROWSER_COOKIE + suffix
    app.state.browser_cookie = cookie
    app.add_middleware(
        SessionMiddleware,
        secret_key=config.session_key.get_secret_value(),
        session_cookie="loregraph_oidc_state" + suffix,
        path=prefix or "/",
        https_only=secure,
        max_age=600,
    )
    provider = OAuth().register(
        "oidc",
        client_id=config.oidc_client_id,
        client_secret=config.oidc_client_secret.get_secret_value(),
        issuer=config.oidc_issuer,
        server_metadata_url=f"{config.oidc_issuer.rstrip('/')}/.well-known/openid-configuration",
        client_kwargs={
            "scope": "openid email profile",
            "code_challenge_method": "S256",
        },
    )

    router = APIRouter(route_class=_AuthPageRoute)

    @router.get("/auth", response_class=HTMLResponse)
    async def account(request: Request) -> HTMLResponse:
        actor = await auth.resolve(
            request.cookies.get(cookie, ""), CredentialKind.BROWSER
        )
        if actor is None:
            return _sign_in_page(site, _notice(request))
        apps = await oauth.connections(actor.id)
        tokens = await auth.personal_tokens(actor.id)
        email = await auth.email(actor.id)
        return _account_page(
            site, actor, email, apps, tokens, mcp_url, _notice(request)
        )

    @router.get("/auth/login", include_in_schema=False)
    async def login(request: Request, connect: UUID | None = None) -> Response:
        request.session.clear()
        if connect:
            request.session[CONNECT] = str(connect)
        try:
            return await provider.authorize_redirect(
                request, f"{config.public_origin}{account_url}/callback"
            )
        except (HTTPError, OAuthError):
            raise HTTPException(
                502,
                "The sign-in service is not responding. Try again in a few minutes.",
            ) from None

    @router.get("/auth/callback", include_in_schema=False)
    async def callback(request: Request) -> Response:
        connect = request.session.get(CONNECT)
        try:
            token = await provider.authorize_access_token(request)
        except (OAuthError, JoseError, HTTPError, ValueError):
            raise HTTPException(
                401, "Your work account could not be verified. Try signing in again."
            ) from None
        finally:
            request.session.clear()
        claims = token.get("userinfo") if token.get("id_token") else None
        actor = await _identify_claims(auth, config, claims or {})
        if actor is None:
            raise HTTPException(
                403,
                "This work account is not invited to this repository. Ask the person "
                "who runs LoreGraph to invite your work email.",
            )
        credential = await auth.issue(actor.id, CredentialKind.BROWSER)
        if credential is None:
            raise HTTPException(
                403, "Your invitation to this repository is no longer active."
            )
        response = RedirectResponse(
            f"{account_url}/connect/{connect}" if connect else account_url,
            303,
            headers={"Cache-Control": "no-store"},
        )
        response.set_cookie(
            cookie,
            credential.secret,
            path=prefix or "/",
            httponly=True,
            secure=secure,
            samesite="lax",
            max_age=int(BROWSER_TTL.total_seconds()),
        )
        return response

    @router.post("/auth/token")
    async def issue_token(request: Request, actor: SignedIn) -> Response:
        name, lifetime = await _token_form(request)
        credential = await auth.issue(
            actor.id,
            CredentialKind.PERSONAL,
            name=name or None,
            lifetime=TOKEN_LIFETIMES[lifetime][1],
        )
        if credential is None:
            raise HTTPException(
                403, "Your invitation to this repository is no longer active."
            )
        # Showing the token after a redirect keeps a reload from creating another one.
        # The session cookie is signed, not encrypted: it holds the token only until
        # the next page reads it, and expires with the sign-in state after 10 minutes.
        request.session[NEW_TOKEN] = {
            "actor": str(actor.id),
            "secret": credential.secret,
            "name": name,
            "expires_at": credential.expires_at.isoformat()
            if credential.expires_at
            else None,
        }
        return RedirectResponse(f"{account_url}/token/new", 303)

    @router.get("/auth/token/new", response_class=HTMLResponse)
    async def new_token(request: Request, actor: SignedIn) -> Response:
        shown = request.session.pop(NEW_TOKEN, None)
        if not shown or shown["actor"] != str(actor.id):
            return RedirectResponse(f"{account_url}?notice=token-shown", 303)
        expires_at = shown["expires_at"]
        return _token_page(
            site,
            shown["secret"],
            shown["name"],
            datetime.fromisoformat(expires_at) if expires_at else None,
            mcp_url,
        )

    @router.post("/auth/token/{identifier}/rename")
    async def rename_token(
        request: Request, identifier: UUID, actor: SignedIn
    ) -> Response:
        name, _ = await _token_form(request)
        if not name:
            raise HTTPException(400, "Enter a token name.")
        if not await auth.rename_personal(actor.id, identifier, name):
            raise HTTPException(404, "This personal token is no longer available.")
        return RedirectResponse(f"{account_url}?notice=token-renamed", 303)

    @router.post("/auth/token/{identifier}/revoke")
    async def revoke_token(identifier: UUID, actor: SignedIn) -> Response:
        await auth.revoke_personal(actor.id, identifier)
        return RedirectResponse(f"{account_url}?notice=token-revoked", 303)

    @router.get("/auth/connect/{identifier}", response_class=HTMLResponse)
    async def connect_app(request: Request, identifier: UUID) -> HTMLResponse:
        pending = await oauth.pending(identifier)
        if pending is None:
            raise HTTPException(404, _REQUEST_GONE)
        actor = await auth.resolve(
            request.cookies.get(cookie, ""), CredentialKind.BROWSER
        )
        if actor is None:
            return render_page(
                site,
                "Sign in",
                card(
                    f"Sign in to connect {pending.client_name}",
                    "Use the work account you were invited with. You can review "
                    "the connection before you approve it.",
                    [
                        Action(
                            "Sign in with your work account",
                            f"{account_url}/login?connect={identifier}",
                            primary=True,
                        )
                    ],
                    icon=logo(36),
                ),
            )
        return _consent_page(site, actor, pending)

    @router.post("/auth/connect/{identifier}")
    async def answer_connection(
        request: Request, identifier: UUID, actor: SignedIn
    ) -> Response:
        async with request.form(max_files=0, max_fields=1) as form:
            decision = form.get("decision")
        if decision == "allow":
            destination = await oauth.approve(identifier, actor.id)
        elif decision == "deny":
            destination = await oauth.decline(identifier)
        else:
            raise HTTPException(400, "Choose whether to connect the app.")
        if destination is None:
            raise HTTPException(404, _REQUEST_GONE)
        return RedirectResponse(destination, 303)

    @router.post("/auth/apps/{identifier}/disconnect")
    async def disconnect_app(identifier: UUID, actor: SignedIn) -> Response:
        await oauth.disconnect(actor.id, identifier)
        return RedirectResponse(f"{account_url}?notice=app-disconnected", 303)

    @router.post("/auth/logout")
    async def logout(request: Request, actor: SignedIn) -> Response:
        await auth.logout(request.cookies[cookie])
        response = RedirectResponse(f"{account_url}?notice=signed-out", 303)
        response.delete_cookie(
            cookie, path=prefix or "/", httponly=True, samesite="lax", secure=secure
        )
        return response

    app.include_router(router)
