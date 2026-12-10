"""Signed OIDC, shared MCP attribution, and credential revocation."""

import base64
import hashlib
import re
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
import jwt
import pytest
from authlib.integrations.starlette_client import OAuth
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from jwt.algorithms import RSAAlgorithm
from pydantic import TypeAdapter, ValidationError
from test_consolidation import ControlledConsolidator, pair

from loregraph.actors import ActorKind
from loregraph.auth.config import AuthSettings, RemoteSettings
from loregraph.auth.store import AuthStore, CredentialKind
from loregraph.config import Settings
from loregraph.consolidation.store import ConsolidationStore
from loregraph.db import Database
from loregraph.errors import LearningError
from loregraph.learnings.models import ActiveLearning, Learning, RememberInput
from loregraph.learnings.store import LearningStore
from loregraph.operations import open_operations, shared_transport
from loregraph.projects import ProjectManifest
from loregraph.server import create_server
from loregraph.web import create_project_app, create_web_app


def fake_oidc(monkeypatch: pytest.MonkeyPatch, config: AuthSettings) -> dict[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    sign_in: dict[str, str] = {}

    def reply(request: httpx2.Request) -> httpx2.Response:
        issuer = config.oidc_issuer
        match request.url.path:
            case "/.well-known/openid-configuration":
                payload = {
                    "issuer": issuer,
                    "authorization_endpoint": issuer + "/authorize",
                    "token_endpoint": issuer + "/token",
                    "jwks_uri": issuer + "/keys",
                }
            case "/keys":
                payload = {"keys": [jwk]}
            case "/token":
                fields = parse_qs(request.content.decode())
                assert fields["code"] == ["example-code"]
                verifier = fields["code_verifier"][0].encode()
                challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier).digest())
                assert challenge.decode().rstrip("=") == sign_in["challenge"]
                now = int(datetime.now(UTC).timestamp())
                token = jwt.encode(
                    {
                        "iss": issuer,
                        "sub": sign_in.get("subject", "ana-permanent-id"),
                        "email": sign_in.get("email", "ana@example.test"),
                        "email_verified": sign_in.get("verified", "yes") == "yes",
                        "name": "Ana",
                        "hd": "example.test",
                        "nonce": sign_in["nonce"],
                        "aud": config.oidc_client_id,
                        "iat": now,
                        "exp": now + 60,
                    },
                    key,
                    algorithm="RS256",
                )
                payload = {
                    "id_token": token,
                    "access_token": "provider-token",
                    "token_type": "Bearer",
                }
            case _:
                raise AssertionError(request.url)
        return httpx2.Response(200, json=payload)

    register = OAuth.register

    def register_test_provider(self: OAuth, name: str, **kwargs: Any):
        kwargs["client_kwargs"]["transport"] = httpx2.MockTransport(reply)
        return register(self, name, **kwargs)

    monkeypatch.setattr(OAuth, "register", register_test_provider)
    return sign_in


@pytest.fixture
def config() -> AuthSettings:
    return AuthSettings.model_validate(
        {
            "public_url": "http://127.0.0.1:8765",
            "oidc_issuer": "https://login.example.test",
            "oidc_client_id": "loregraph-test",
            "oidc_client_secret": "test-client-secret",
            "session_key": "test-state-key-for-the-disposable-db",
            "oidc_hosted_domain": "example.test",
        }
    )


def use_app_transport(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    def mcp_client(
        headers: dict[str, str] | None = None,
        timeout: httpx2.Timeout | None = None,
        auth: httpx2.Auth | None = None,
        **kwargs: Any,
    ) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            headers=headers,
            timeout=timeout,
            auth=auth,
            **kwargs,
        )

    monkeypatch.setattr(
        "loregraph.operations.StreamableHttpTransport",
        partial(StreamableHttpTransport, httpx_client_factory=mcp_client),
    )


async def callback(
    browser: httpx2.AsyncClient, sign_in: dict[str, str], prefix: str = ""
) -> httpx2.Response:
    init = await browser.get(f"{prefix}/auth/login")
    assert init.status_code == 302
    params = parse_qs(urlsplit(init.headers["location"]).query)
    assert params["code_challenge_method"] == ["S256"]
    assert params["redirect_uri"] == [
        f"{str(browser.base_url).rstrip('/')}{prefix}/auth/callback"
    ]
    sign_in["nonce"] = params["nonce"][0]
    sign_in["challenge"] = params["code_challenge"][0]
    return await browser.get(
        f"{prefix}/auth/callback",
        params={"code": "example-code", "state": params["state"][0]},
    )


def test_browser_sign_in_and_mcp_share_verified_attribution(
    store: LearningStore,
    submission: RememberInput,
    config: AuthSettings,
    run,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sign_in = fake_oidc(monkeypatch, config)
    auth = AuthStore(store.database)
    app = create_web_app(store, sign_in=config)
    use_app_transport(app, monkeypatch)

    async def scenario() -> None:
        async with Client(create_server(store)) as local:
            local_tools = {tool.name for tool in await local.list_tools()}
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url=config.public_origin
            ) as browser,
        ):
            assert (await browser.get("/api/explorer/learnings")).status_code == 401
            assert (await callback(browser, sign_in)).status_code == 403
            await auth.invite("Ana@example.test")
            sign_in["verified"] = "no"
            assert (await callback(browser, sign_in)).status_code == 403
            sign_in["verified"] = "yes"
            assert (await callback(browser, sign_in)).status_code == 303
            actor = (await browser.get("/api/me")).json()
            assert actor["kind"] == ActorKind.VERIFIED_PERSON
            sign_in["email"] = "renamed@example.test"
            assert (await callback(browser, sign_in)).status_code == 303
            assert (await browser.get("/api/me")).json()["id"] == actor["id"]
            sign_in["email"] = "ana@example.test"
            sign_in["subject"] = "different-account"
            assert (await callback(browser, sign_in)).status_code == 403

            account = await browser.get("/auth")
            assert account.headers["referrer-policy"] == "same-origin"
            assert (await browser.post("/auth/token")).status_code == 403
            assert (
                await browser.post(
                    "/auth/token", headers={"Origin": "https://other.example"}
                )
            ).status_code == 403
            origin = {"Origin": config.public_origin}
            issued = await browser.post("/auth/token", headers=origin)
            assert issued.status_code == 200
            token = re.search(r'<code id="personal-token">([^<]+)</code>', issued.text)
            assert token is not None
            remote = RemoteSettings.model_validate(
                {"shared_url": config.public_url, "personal_token": token[1]}
            )

            async with Client(shared_transport(remote)) as client:
                assert {tool.name for tool in await client.list_tools()} == local_tools
                assert "module_set" not in local_tools

            async with open_operations(remote=remote) as ops:
                assert ops.local_graph is None
                await ops.check()
                saved = await ops.call(
                    "remember", TypeAdapter(Learning), request=submission
                )
                assert str(saved.created_by) == actor["id"]
                assert saved.revisions[0].evidence.submitted_by == saved.created_by
                assert (
                    await ops.call("learning_list", TypeAdapter(list[ActiveLearning]))
                )[0].id == saved.id

            assert (await browser.get(f"/api/explorer/learnings/{saved.id}")).json()[
                "created_by"
            ] == actor["id"]
            assert (
                await browser.post(
                    "/api/explorer/graph/query",
                    json={"statement": "MATCH (n) RETURN n"},
                    headers={"Origin": config.public_origin},
                )
            ).status_code == 404
            await pair(store)
            comparisons = ConsolidationStore(
                store.database, ControlledConsolidator("retire"), store.embedder
            )
            comparison = await comparisons.process((await comparisons.scan())[0])
            reviewed = await browser.post(
                f"/api/explorer/consolidations/{comparison.id}/decision",
                params={"accept": "false"},
                json={
                    "expected_version": comparison.version,
                    "reason": "Keep both rules.",
                },
                headers=origin,
            )
            assert reviewed.status_code == 200, reviewed.text
            assert reviewed.json()["reviewed_by"] == actor["id"]

            assert (await browser.post("/mcp/", json={})).status_code == 401
            assert (
                await browser.get("/api/me", headers={"Host": "foreign.example"})
            ).status_code == 400
            assert saved.created_by is not None
            identifier = (await auth.personal_tokens(saved.created_by))[0]
            assert (
                await browser.post(f"/auth/token/{identifier}/revoke", headers=origin)
            ).status_code == 303
            assert await auth.resolve(token[1], CredentialKind.PERSONAL) is None
            with pytest.raises(LearningError, match=r"[Ss]hared LoreGraph"):
                async with open_operations(remote=remote) as ops:
                    await ops.check()

            second = await auth.issue(saved.created_by, CredentialKind.PERSONAL)
            assert second
            assert await auth.revoke("ana@example.test")
            assert (await browser.get("/api/me")).status_code == 401
            assert await auth.resolve(second.secret, CredentialKind.PERSONAL) is None
            await auth.invite("ana@example.test")
            assert await auth.resolve(second.secret, CredentialKind.PERSONAL) is None
            assert (await store.inspect(saved.id)).created_by == saved.created_by

    run(scenario())


def test_project_connections_isolate_credentials_and_memory(
    store: LearningStore,
    second_database_settings: Settings,
    config: AuthSettings,
    submission: RememberInput,
    run,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sign_in = fake_oidc(monkeypatch, config)
    graphs = {
        "billing": store,
        "platform": LearningStore(Database(second_database_settings), store.embedder),
    }
    app = create_project_app(graphs, sign_in=config)
    use_app_transport(app, monkeypatch)

    async def scenario() -> None:
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url=config.public_origin
            ) as browser,
        ):
            assert (await browser.post("/mcp/")).status_code == 404
            assert (await browser.post("/projects/unknown/mcp/")).status_code == 404
            tokens: dict[str, str] = {}
            for name, graph in graphs.items():
                prefix = f"/projects/{name}"
                assert (await browser.get(prefix)).headers["location"] == prefix + "/"
                assert (await browser.get(prefix + "/api/me")).status_code == 401
                assert (await callback(browser, sign_in, prefix)).status_code == 403
                await AuthStore(graph.database).invite("ana@example.test")
                signed_in = await callback(browser, sign_in, prefix)
                assert signed_in.status_code == 303
                assert signed_in.headers["location"] == prefix + "/auth"
                account = await browser.get(prefix + "/auth")
                assert f'action="{prefix}/auth/token"' in account.text
                issued = await browser.post(
                    prefix + "/auth/token", headers={"Origin": config.public_origin}
                )
                assert config.public_origin + prefix + "/mcp/" in issued.text
                token = re.search(
                    r'<code id="personal-token">([^<]+)</code>', issued.text
                )
                assert token
                tokens[name] = token[1]
                remote = RemoteSettings.model_validate(
                    {
                        "shared_url": config.public_origin + prefix,
                        "personal_token": token[1],
                    }
                )
                async with open_operations(remote=remote) as ops:
                    assert (
                        await ops.call(
                            "learning_list", TypeAdapter(list[ActiveLearning])
                        )
                        == []
                    )
                    await ops.call(
                        "remember",
                        TypeAdapter(Learning),
                        request=submission.model_copy(
                            update={"guidance": f"Guidance for {name}."}
                        ),
                    )

            for name, other_name in [("billing", "platform"), ("platform", "billing")]:
                prefix = f"/projects/{name}"
                listed = await browser.get(prefix + "/api/explorer/learnings")
                assert listed.headers["cache-control"] == "no-store"
                assert [item["guidance"] for item in listed.json()["items"]] == [
                    f"Guidance for {name}."
                ]
                denied = await browser.post(
                    prefix + "/mcp/",
                    headers={"Authorization": "Bearer " + tokens[other_name]},
                    json={},
                )
                assert denied.status_code == 401
            assert (
                await browser.post(
                    "/projects/billing/auth/logout",
                    headers={"Origin": config.public_origin},
                )
            ).status_code == 303
            assert (await browser.get("/projects/billing/api/me")).status_code == 401
            assert (await browser.get("/projects/platform/api/me")).status_code == 200

    run(scenario())


def test_project_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOREGRAPH_NEO4J_DATABASE", raising=False)
    manifest = tmp_path / "projects.toml"
    manifest.write_text('[projects]\nbilling = "billing.env"\n')
    with pytest.raises(LearningError, match="Missing environment file for billing"):
        ProjectManifest.load_settings(manifest)
    (tmp_path / "billing.env").write_text(
        "LOREGRAPH_NEO4J_PASSWORD=unit-test\nLOREGRAPH_NEO4J_DATABASE=billing\n"
    )
    assert (
        ProjectManifest.load_settings(manifest)["billing"].neo4j_database == "billing"
    )
    manifest.write_text('[projects]\n"../other" = "billing.env"\n')
    with pytest.raises(ValidationError):
        ProjectManifest.load_settings(manifest)


def test_reject_duplicate_database(
    store: LearningStore, config: AuthSettings, run
) -> None:
    app = create_project_app(
        {
            "billing": store,
            "platform": LearningStore(
                Database(store.database.settings), store.embedder
            ),
        },
        sign_in=config,
    )

    async def start() -> None:
        async with app.router.lifespan_context(app):
            pytest.fail("An aliased database was exposed under two projects.")

    with pytest.raises(ValueError, match="billing and platform use the same"):
        run(start())
