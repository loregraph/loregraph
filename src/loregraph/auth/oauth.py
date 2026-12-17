"""Let MCP clients connect with OAuth as well as with personal tokens.

LoreGraph is the authorization server for its own MCP endpoint. Clients
register themselves, the signed-in member approves each connection on an
account page, and each approved connection gets one-hour access tokens and a
refresh token that rotates on every use. Personal tokens keep working.
"""

from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import Any
from uuid import UUID, uuid4

from fastmcp.server.auth import AccessToken, OAuthProvider
from mcp.server.auth.provider import (
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from neo4j import AsyncManagedTransaction
from pydantic import AnyUrl, BaseModel, field_validator
from starlette.routing import Route

from loregraph.actors import Actor
from loregraph.auth.store import (
    LAST_USED_INTERVAL,
    AuthStore,
    CredentialKind,
    digest_secret,
    native_time,
)

REQUEST_TTL = timedelta(minutes=10)
CODE_TTL = timedelta(minutes=5)
ACCESS_TTL = timedelta(hours=1)
CLIENT_NAME_MAX_LENGTH = 80
_MCP_PATH = "/"


class ConnectionRequest(BaseModel):
    """An app's request to connect, waiting for the member to approve it."""

    id: UUID
    client_name: str
    redirect_uri: str


class Connection(BaseModel):
    """An app the member allowed to use LoreGraph as them."""

    id: UUID
    client_name: str
    created_at: datetime
    last_used_at: datetime | None

    @field_validator("created_at", "last_used_at", mode="before")
    @classmethod
    def _native(cls, value: object) -> object:
        return native_time(value)


def _client_name(client: OAuthClientInformationFull) -> str:
    name = " ".join((client.client_name or "").split())
    return name[:CLIENT_NAME_MAX_LENGTH] or "Unnamed app"


def _issue_tokens(
    grant: str, client_id: str, now: datetime
) -> tuple[OAuthToken, dict[str, Any]]:
    access, refresh = token_urlsafe(32), token_urlsafe(32)
    token = OAuthToken(
        access_token=access,
        token_type="Bearer",
        expires_in=int(ACCESS_TTL.total_seconds()),
        refresh_token=refresh,
    )
    parameters = {
        "grant": grant,
        "client": client_id,
        "now": now,
        "access_id": str(uuid4()),
        "access": digest_secret(access),
        "access_kind": CredentialKind.OAUTH_ACCESS.value,
        "access_expires": now + ACCESS_TTL,
        "refresh_id": str(uuid4()),
        "refresh": digest_secret(refresh),
        "refresh_kind": CredentialKind.OAUTH_REFRESH.value,
    }
    return token, parameters


_CREATE_TOKENS = (
    "CREATE (m)-[:HAS_CREDENTIAL]->(:AuthCredential {id: $access_id, "
    "kind: $access_kind, digest: $access, grant: $grant, client_id: $client, "
    "created_at: $now, expires_at: $access_expires}) "
    "CREATE (m)-[:HAS_CREDENTIAL]->(:AuthCredential {id: $refresh_id, "
    "kind: $refresh_kind, digest: $refresh, grant: $grant, client_id: $client, "
    "created_at: $now}) "
)


async def _approve(
    tx: AsyncManagedTransaction, request_id: str, actor_id: str, code: str
) -> dict[str, Any] | None:
    now = datetime.now(UTC)
    result = await tx.run(
        "MATCH (r:OAuthRequest {id: $request}) WHERE r.expires_at > $now "
        "MATCH (m:AuthMember {id: $actor}) WHERE m.enabled "
        "OPTIONAL MATCH (m)-[:HAS_CREDENTIAL]->(old:AuthCredential {kind: $kind}) "
        "WHERE old.expires_at <= $now "
        "WITH r, m, collect(old) AS expired "
        "FOREACH (old IN expired | DETACH DELETE old) "
        "CREATE (m)-[:HAS_CREDENTIAL]->(:AuthCredential {id: $id, kind: $kind, "
        "digest: $digest, client_id: r.client_id, client_name: r.client_name, "
        "redirect_uri: r.redirect_uri, redirect_uri_explicit: r.redirect_uri_explicit, "
        "code_challenge: r.code_challenge, scopes: r.scopes, resource: r.resource, "
        "created_at: $now, expires_at: $expires}) "
        "WITH r, r.redirect_uri AS redirect_uri, r.state AS state "
        "DETACH DELETE r RETURN redirect_uri, state",
        request=request_id,
        actor=actor_id,
        now=now,
        kind=CredentialKind.OAUTH_CODE.value,
        id=str(uuid4()),
        digest=digest_secret(code),
        expires=now + CODE_TTL,
    )
    row = await result.single()
    return row.data() if row else None


async def _decline(
    tx: AsyncManagedTransaction, request_id: str
) -> dict[str, Any] | None:
    result = await tx.run(
        "MATCH (r:OAuthRequest {id: $request}) WHERE r.expires_at > $now "
        "WITH r, r.redirect_uri AS redirect_uri, r.state AS state "
        "DETACH DELETE r RETURN redirect_uri, state",
        request=request_id,
        now=datetime.now(UTC),
    )
    row = await result.single()
    return row.data() if row else None


async def _redeem_code(
    tx: AsyncManagedTransaction, code: str, client_id: str
) -> OAuthToken | None:
    grant = str(uuid4())
    token, parameters = _issue_tokens(grant, client_id, datetime.now(UTC))
    result = await tx.run(
        "MATCH (m:AuthMember)-[:HAS_CREDENTIAL]->(c:AuthCredential {digest: $code}) "
        "WHERE c.kind = $code_kind AND c.client_id = $client "
        "AND c.expires_at > $now AND m.enabled "
        "WITH m, c, c.client_name AS name, c.resource AS resource "
        "DETACH DELETE c "
        "CREATE (m)-[:HAS_CREDENTIAL]->(:AuthCredential {id: $grant, kind: $grant_kind, "
        "client_id: $client, client_name: name, resource: resource, created_at: $now}) "
        + _CREATE_TOKENS
        + "RETURN $grant AS grant",
        code=digest_secret(code),
        code_kind=CredentialKind.OAUTH_CODE.value,
        grant_kind=CredentialKind.OAUTH_GRANT.value,
        **parameters,
    )
    return token if await result.single() else None


async def _rotate(
    tx: AsyncManagedTransaction, refresh: str, client_id: str
) -> OAuthToken | None:
    result = await tx.run(
        "MATCH (m:AuthMember)-[:HAS_CREDENTIAL]->(r:AuthCredential {digest: $digest}) "
        "WHERE r.kind = $kind AND r.client_id = $client AND m.enabled "
        "RETURN r.grant AS grant",
        digest=digest_secret(refresh),
        kind=CredentialKind.OAUTH_REFRESH.value,
        client=client_id,
    )
    row = await result.single()
    if row is None:
        return None
    token, parameters = _issue_tokens(row["grant"], client_id, datetime.now(UTC))
    result = await tx.run(
        "MATCH (m:AuthMember)-[:HAS_CREDENTIAL]->(r:AuthCredential {digest: $old}) "
        "MATCH (m)-[:HAS_CREDENTIAL]->(g:AuthCredential {id: $grant}) "
        "OPTIONAL MATCH (m)-[:HAS_CREDENTIAL]->(stale:AuthCredential "
        "{grant: $grant, kind: $access_kind}) WHERE stale.expires_at <= $now "
        "WITH m, r, g, collect(stale) AS expired "
        "FOREACH (stale IN expired | DETACH DELETE stale) "
        "SET g.last_used_at = $now "
        "DETACH DELETE r " + _CREATE_TOKENS + "RETURN g.id AS grant",
        old=digest_secret(refresh),
        **parameters,
    )
    return token if await result.single() else None


class LoreGraphOAuth(OAuthProvider):
    """Authorize MCP clients for one repository and verify their bearer tokens."""

    def __init__(self, store: AuthStore, *, mcp_url: str, connect_url: str) -> None:
        # The SDK mounts its OAuth routes inside the MCP app, so they share its URL.
        super().__init__(
            base_url=mcp_url,
            client_registration_options=ClientRegistrationOptions(enabled=True),
            revocation_options=RevocationOptions(enabled=True),
        )
        self.store = store
        self.database = store.database
        self.resource = f"{mcp_url.rstrip('/')}/"
        self.connect_url = connect_url

    def discovery_routes(self) -> list[Route]:
        """Routes clients use to discover this server. Mount them at the host root."""
        routes = [
            route
            for route in self.get_well_known_routes(_MCP_PATH)
            if route.path != "/.well-known/openid-configuration"
        ]
        resource_route = next(
            route
            for route in routes
            if route.path.startswith("/.well-known/oauth-protected-resource")
        )
        # Some clients drop the MCP URL's trailing slash before discovery.
        routes.append(
            Route(
                resource_route.path.rstrip("/"),
                endpoint=resource_route.endpoint,
                methods=resource_route.methods,
            )
        )
        return routes

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (c:OAuthClient {id: $id}) RETURN c.info AS info", id=client_id
            )
            row = await result.single()
        return (
            OAuthClientInformationFull.model_validate_json(row["info"]) if row else None
        )

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        async with self.database.session() as session:
            await (
                await session.run(
                    "MERGE (c:OAuthClient {id: $id}) "
                    "ON CREATE SET c.created_at = $now SET c.info = $info",
                    id=client_info.client_id,
                    info=client_info.model_dump_json(),
                    now=datetime.now(UTC),
                )
            ).consume()

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        if params.resource and params.resource.rstrip("/") != self.resource.rstrip("/"):
            raise AuthorizeError(
                "invalid_target", "This server only issues tokens for its MCP endpoint."
            )
        request_id = uuid4()
        now = datetime.now(UTC)
        async with self.database.session() as session:
            await (
                await session.run(
                    "MATCH (r:OAuthRequest) WHERE r.expires_at <= $now DETACH DELETE r",
                    now=now,
                )
            ).consume()
            await (
                await session.run(
                    "CREATE (:OAuthRequest {id: $id, client_id: $client, "
                    "client_name: $name, redirect_uri: $redirect_uri, "
                    "redirect_uri_explicit: $explicit, code_challenge: $challenge, "
                    "state: $state, scopes: $scopes, resource: $resource, "
                    "expires_at: $expires})",
                    id=str(request_id),
                    client=client.client_id,
                    name=_client_name(client),
                    redirect_uri=str(params.redirect_uri),
                    explicit=params.redirect_uri_provided_explicitly,
                    challenge=params.code_challenge,
                    state=params.state,
                    scopes=params.scopes or [],
                    resource=params.resource,
                    expires=now + REQUEST_TTL,
                )
            ).consume()
        return f"{self.connect_url}/{request_id}"

    async def pending(self, request_id: UUID) -> ConnectionRequest | None:
        """Return a connection request that is still waiting for approval."""
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (r:OAuthRequest {id: $id}) WHERE r.expires_at > $now "
                "RETURN r.id AS id, r.client_name AS client_name, "
                "r.redirect_uri AS redirect_uri",
                id=str(request_id),
                now=datetime.now(UTC),
            )
            row = await result.single()
        return ConnectionRequest.model_validate(row.data()) if row else None

    async def approve(self, request_id: UUID, actor_id: UUID) -> str | None:
        """Approve a request and return the client URL that receives the code."""
        code = token_urlsafe(32)
        async with self.database.session() as session:
            row = await session.execute_write(
                _approve, str(request_id), str(actor_id), code
            )
        if row is None:
            return None
        return construct_redirect_uri(
            row["redirect_uri"], code=code, state=row["state"]
        )

    async def decline(self, request_id: UUID) -> str | None:
        """Decline a request and return the client URL that receives the refusal."""
        async with self.database.session() as session:
            row = await session.execute_write(_decline, str(request_id))
        if row is None:
            return None
        return construct_redirect_uri(
            row["redirect_uri"],
            error="access_denied",
            error_description="The connection was not approved.",
            state=row["state"],
        )

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (m:AuthMember)-[:HAS_CREDENTIAL]->"
                "(c:AuthCredential {digest: $digest}) "
                "WHERE c.kind = $kind AND c.client_id = $client AND m.enabled "
                "RETURN c.scopes AS scopes, c.expires_at AS expires_at, "
                "c.code_challenge AS code_challenge, c.redirect_uri AS redirect_uri, "
                "c.redirect_uri_explicit AS explicit, c.resource AS resource, "
                "m.id AS subject",
                digest=digest_secret(authorization_code),
                kind=CredentialKind.OAUTH_CODE.value,
                client=client.client_id,
            )
            row = await result.single()
        if row is None:
            return None
        return AuthorizationCode(
            code=authorization_code,
            scopes=row["scopes"] or [],
            expires_at=row["expires_at"].to_native().timestamp(),
            client_id=client.client_id,
            code_challenge=row["code_challenge"],
            redirect_uri=AnyUrl(row["redirect_uri"]),
            redirect_uri_provided_explicitly=row["explicit"],
            resource=row["resource"],
            subject=row["subject"],
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        async with self.database.session() as session:
            token = await session.execute_write(
                _redeem_code, authorization_code.code, client.client_id
            )
        if token is None:
            raise TokenError(
                "invalid_grant", "The authorization code was already used or expired."
            )
        return token

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (m:AuthMember)-[:HAS_CREDENTIAL]->"
                "(r:AuthCredential {digest: $digest}) "
                "WHERE r.kind = $kind AND r.client_id = $client AND m.enabled "
                "RETURN m.id AS subject",
                digest=digest_secret(refresh_token),
                kind=CredentialKind.OAUTH_REFRESH.value,
                client=client.client_id,
            )
            row = await result.single()
        if row is None:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=client.client_id,
            scopes=[],
            subject=row["subject"],
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        async with self.database.session() as session:
            token = await session.execute_write(
                _rotate, refresh_token.token, client.client_id
            )
        if token is None:
            raise TokenError("invalid_grant", "The refresh token was already used.")
        return token

    async def load_access_token(self, token: str) -> AccessToken | None:
        if len(token) != 43:
            return None
        now = datetime.now(UTC)
        async with self.database.session() as session:
            # Mark use at most hourly, as personal tokens do, to avoid a write per request.
            result = await session.run(
                "MATCH (m:AuthMember)-[:HAS_CREDENTIAL]->"
                "(c:AuthCredential {digest: $digest}) "
                "WHERE c.kind = $kind AND c.expires_at > $now AND m.enabled "
                "MATCH (m)-[:HAS_CREDENTIAL]->(g:AuthCredential {id: c.grant}) "
                "MATCH (a:Actor {id: m.id}) "
                "FOREACH (_ IN CASE WHEN coalesce(g.last_used_at < $stale, true) "
                "THEN [1] ELSE [] END | SET g.last_used_at = $now) "
                "RETURN a.id AS id, a.kind AS kind, a.name AS name, "
                "c.client_id AS client_id, c.expires_at AS expires_at",
                digest=digest_secret(token),
                kind=CredentialKind.OAUTH_ACCESS.value,
                now=now,
                stale=now - LAST_USED_INTERVAL,
            )
            row = await result.single()
        if row is not None:
            actor = Actor(id=row["id"], kind=row["kind"], name=row["name"])
            return _access(
                token,
                actor,
                row["client_id"],
                int(row["expires_at"].to_native().timestamp()),
            )
        actor = await self.store.resolve(token, CredentialKind.PERSONAL)
        return _access(token, actor, str(actor.id), None) if actor else None

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        async with self.database.session() as session:
            await (
                await session.run(
                    "MATCH (m:AuthMember)-[:HAS_CREDENTIAL]->"
                    "(c:AuthCredential {digest: $digest}) WHERE c.kind IN $kinds "
                    "MATCH (m)-[:HAS_CREDENTIAL]->(linked:AuthCredential) "
                    "WHERE linked.id = c.grant OR linked.grant = c.grant "
                    "DETACH DELETE linked",
                    digest=digest_secret(token.token),
                    kinds=[
                        CredentialKind.OAUTH_ACCESS.value,
                        CredentialKind.OAUTH_REFRESH.value,
                    ],
                )
            ).consume()

    async def connections(self, actor_id: UUID) -> list[Connection]:
        """List the apps a member has connected."""
        async with self.database.session() as session:
            result = await session.run(
                "MATCH (:AuthMember {id: $actor})-[:HAS_CREDENTIAL]->"
                "(g:AuthCredential {kind: $kind}) "
                "RETURN g.id AS id, g.client_name AS client_name, "
                "g.created_at AS created_at, g.last_used_at AS last_used_at "
                "ORDER BY g.created_at DESC",
                actor=str(actor_id),
                kind=CredentialKind.OAUTH_GRANT.value,
            )
            return [Connection.model_validate(row) for row in await result.data()]

    async def disconnect(self, actor_id: UUID, connection_id: UUID) -> None:
        """Remove a connected app and every token issued to it."""
        async with self.database.session() as session:
            await (
                await session.run(
                    "MATCH (m:AuthMember {id: $actor})-[:HAS_CREDENTIAL]->"
                    "(g:AuthCredential {id: $id, kind: $kind}) "
                    "OPTIONAL MATCH (m)-[:HAS_CREDENTIAL]->(t:AuthCredential {grant: $id}) "
                    "WITH g, collect(t) AS tokens "
                    "FOREACH (t IN tokens | DETACH DELETE t) DETACH DELETE g",
                    actor=str(actor_id),
                    id=str(connection_id),
                    kind=CredentialKind.OAUTH_GRANT.value,
                )
            ).consume()


def _access(
    token: str, actor: Actor, client_id: str, expires_at: int | None
) -> AccessToken:
    return AccessToken(
        token=token,
        client_id=client_id,
        scopes=[],
        expires_at=expires_at,
        subject=str(actor.id),
        claims={"actor": actor.model_dump(mode="json")},
    )
