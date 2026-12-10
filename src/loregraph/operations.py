"""Use the same operations through in-process or shared MCP."""

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from fastmcp.server import create_proxy
from fastmcp.server.providers.proxy import FastMCPProxy, ProxyClient
from httpx2 import HTTPError, HTTPStatusError
from mcp.shared.exceptions import MCPError
from pydantic import TypeAdapter

from loregraph.auth.config import RemoteSettings, service_url
from loregraph.config import Settings
from loregraph.db import Database
from loregraph.errors import LearningError
from loregraph.learnings.store import LearningStore
from loregraph.server import create_server

_ARGUMENTS = TypeAdapter(dict[str, Any])


def shared_transport(config: RemoteSettings) -> StreamableHttpTransport:
    if config.shared_url is None or config.personal_token is None:
        raise ValueError("Set both the shared URL and personal token.")
    return StreamableHttpTransport(
        f"{service_url(config.shared_url, allow_project=True)}/mcp/",
        headers={"Authorization": f"Bearer {config.personal_token.get_secret_value()}"},
    )


def shared_proxy(config: RemoteSettings) -> FastMCPProxy:
    return create_proxy(
        ProxyClient(shared_transport(config), forward_incoming_headers=False),
        name="LoreGraph",
    )


class Operations:
    def __init__(
        self, client: Client, stack: AsyncExitStack, local_graph: LearningStore | None
    ) -> None:
        self.client = client
        self.stack = stack
        self.local_graph = local_graph

    async def _connection(self) -> Client:
        # Connect lazily so ignored hook events do not contact a server.
        if not self.client.is_connected():
            try:
                await self.stack.enter_async_context(self.client)
            except RuntimeError as exc:
                if self.local_graph is not None:
                    raise
                raise LearningError(
                    "Could not connect to shared LoreGraph. Check its URL and personal token."
                ) from exc
        return self.client

    async def check(self) -> None:
        if self.local_graph is not None:
            await self.local_graph.database.connect()
        else:
            await (await self._connection()).list_tools()

    async def call[T](
        self, tool: str, result: TypeAdapter[T], **arguments: object
    ) -> T:
        payload = _ARGUMENTS.dump_python(arguments, mode="json")
        client = await self._connection()
        response = await client.call_tool(tool, payload)
        return result.validate_python(response.data, from_attributes=True)


@asynccontextmanager
async def open_operations(
    *,
    remote: RemoteSettings | None = None,
    env_file: Path | None = None,
    graph: LearningStore | None = None,
) -> AsyncGenerator[Operations]:
    selection = remote if remote is not None else RemoteSettings.load(env_file)
    try:
        async with AsyncExitStack() as stack:
            if selection.shared_url is not None:
                yield Operations(
                    Client(shared_transport(selection), timeout=120), stack, None
                )
            else:
                local = graph
                if local is None:
                    settings = (
                        Settings(_env_file=env_file) if env_file else Settings.load()
                    )
                    local = LearningStore(
                        await stack.enter_async_context(Database(settings))
                    )
                yield Operations(
                    Client(create_server(local), timeout=120), stack, local
                )
    except ToolError as exc:
        raise LearningError(str(exc)) from None
    except HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            raise LearningError(
                "Shared access was denied. Check your invitation and personal token."
            ) from None
        raise LearningError(
            "The shared LoreGraph service rejected the request."
        ) from None
    except MCPError:
        raise LearningError(
            "Shared LoreGraph rejected the request. Check your membership and personal token."
        ) from None
    except HTTPError:
        raise LearningError("Could not reach the shared LoreGraph service.") from None
