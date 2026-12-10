"""Browser sign-in and personal token management."""

import json
from collections.abc import Mapping
from html import escape
from typing import Annotated, Any
from uuid import UUID

from authlib.integrations.base_client import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AccessToken, TokenVerifier
from fastmcp.server.dependencies import get_access_token
from httpx2 import HTTPError
from joserfc.errors import JoseError
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import HTMLResponse, RedirectResponse

from loregraph.actors import Actor
from loregraph.auth.config import AuthSettings
from loregraph.auth.store import BROWSER_TTL, AuthStore, CredentialKind

BROWSER_COOKIE = "loregraph_session"


class PersonalTokens(TokenVerifier):
    def __init__(self, store: AuthStore) -> None:
        super().__init__()
        self.store = store

    async def verify_token(self, token: str) -> AccessToken | None:
        actor = await self.store.resolve(token, CredentialKind.PERSONAL)
        if actor is None:
            return None
        return AccessToken(
            token=token,
            client_id=str(actor.id),
            subject=str(actor.id),
            scopes=[],
            claims={"actor": actor.model_dump(mode="json")},
        )


def verified_mcp_actor() -> Actor:
    access = get_access_token()
    if access is None or "actor" not in access.claims:
        raise ToolError("This shared service requires a LoreGraph personal token.")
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


def _page(contents: str) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        "<title>LoreGraph account</title><main><h1>LoreGraph</h1>"
        + contents
        + "</main></html>",
        headers={
            "Cache-Control": "no-store",
            # Form submissions need an Origin header the service can validate.
            "Referrer-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'none'; form-action 'self'; frame-ancestors 'none'",
        },
    )


def mount_sign_in(
    app: FastAPI,
    auth: AuthStore,
    config: AuthSettings,
    *,
    project: str | None = None,
    explorer: bool = False,
) -> None:
    secure = config.public_origin.startswith("https://")
    prefix = f"/projects/{project}" if project else ""
    account_url = f"{prefix}/auth"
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

    @app.get("/auth", response_class=HTMLResponse)
    async def account(request: Request) -> HTMLResponse:
        actor = await auth.resolve(
            request.cookies.get(cookie, ""), CredentialKind.BROWSER
        )
        if actor is None:
            return _page(
                f'<p><a href="{account_url}/login">Sign in with your work account</a></p>'
            )
        tokens = await auth.personal_tokens(actor.id)
        buttons = "".join(
            f"<li><code>{identifier}</code> "
            f'<form method="post" action="{account_url}/token/{identifier}/revoke">'
            "<button>Revoke token</button></form></li>"
            for identifier in tokens
        )
        token_list = (
            f"<h2>Active personal tokens</h2><ul>{buttons}</ul>" if tokens else ""
        )
        explorer_link = (
            f'<p><a href="{prefix}/">Open the learning explorer</a></p>'
            if explorer
            else ""
        )
        return _page(
            f"<p>Signed in as {escape(actor.name)}.</p>"
            f'<form method="post" action="{account_url}/token"><button>Create a personal token</button></form>'
            f'<form method="post" action="{account_url}/logout"><button>Sign out</button></form>'
            + explorer_link
            + token_list
        )

    @app.get("/auth/login", include_in_schema=False)
    async def login(request: Request) -> Response:
        request.session.clear()
        try:
            return await provider.authorize_redirect(
                request, f"{config.public_origin}{account_url}/callback"
            )
        except (HTTPError, OAuthError):
            raise HTTPException(502, "The identity provider is unavailable.") from None

    @app.get("/auth/callback", include_in_schema=False)
    async def callback(request: Request) -> Response:
        try:
            token = await provider.authorize_access_token(request)
        except (OAuthError, JoseError, HTTPError, ValueError):
            raise HTTPException(
                401, "The identity provider could not verify sign-in."
            ) from None
        finally:
            request.session.clear()
        claims = token.get("userinfo") if token.get("id_token") else None
        actor = await _identify_claims(auth, config, claims or {})
        if actor is None:
            raise HTTPException(
                403, "Ask the operator for an invitation to this repository."
            )
        credential = await auth.issue(actor.id, CredentialKind.BROWSER)
        if credential is None:
            raise HTTPException(403, "The invitation is no longer active.")
        response = RedirectResponse(
            account_url, 303, headers={"Cache-Control": "no-store"}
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

    @app.post("/auth/token", response_class=HTMLResponse)
    async def issue_token(actor: SignedIn) -> HTMLResponse:
        credential = await auth.issue(actor.id, CredentialKind.PERSONAL)
        if credential is None:
            raise HTTPException(403, "The invitation is no longer active.")
        return _page(
            "<h2>Personal token</h2><p>Copy it now. It is shown once.</p>"
            f'<p><code id="personal-token">{escape(credential.secret)}</code></p>'
            "<p>Set your agent's MCP connection to Streamable HTTP and use this token "
            f"as its bearer token for <code>{mcp_url}</code>.</p>"
            f'<p><a href="{account_url}">Back to your account</a></p>'
        )

    @app.post("/auth/token/{identifier}/revoke")
    async def revoke_token(identifier: UUID, actor: SignedIn) -> Response:
        await auth.revoke_personal(actor.id, identifier)
        return RedirectResponse(account_url, 303)

    @app.post("/auth/logout")
    async def logout(request: Request, actor: SignedIn) -> Response:
        await auth.logout(request.cookies[cookie])
        response = RedirectResponse(account_url, 303)
        response.delete_cookie(
            cookie, path=prefix or "/", httponly=True, samesite="lax", secure=secure
        )
        return response
