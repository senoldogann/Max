"""Authenticated, stateless Streamable HTTP for the local Claude process."""

from __future__ import annotations

import secrets
from typing import cast

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from maxd.agent.tools.registry import JsonObject, ToolRegistry
from maxd.browser.service import BrowserService

MCP_PATH = "/mcp"


class LocalMcp:
    def __init__(self, browser: BrowserService, registry: ToolRegistry) -> None:
        self.browser = browser
        self.token = secrets.token_urlsafe(32)
        self._authorization = f"Bearer {self.token}".encode("ascii")
        server: Server = Server("max")

        @server.list_tools()
        async def list_tools() -> list[types.Tool]:
            return [
                types.Tool(
                    name=spec.name, description=spec.description, inputSchema=spec.input_schema
                )
                for spec in registry.specs
            ]

        @server.call_tool(validate_input=False)
        async def call_tool(name: str, arguments: dict[str, object]) -> types.CallToolResult:
            result = await registry.call(name, cast(JsonObject, arguments))
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=result.text)], isError=result.is_error
            )

        self.sessions = StreamableHTTPSessionManager(
            app=server,
            json_response=True,
            stateless=True,
            max_request_body_size=256 * 1024,
            security_settings=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=["127.0.0.1", "127.0.0.1:*"],
                allowed_origins=[],
            ),
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        source = scope.get("client")
        if not source or source[0] != "127.0.0.1":
            await Response(status_code=403)(scope, receive, send)
            return
        values = Headers(scope=scope).getlist("authorization")
        if len(values) != 1 or not secrets.compare_digest(
            values[0].encode("latin-1"), self._authorization
        ):
            await Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})(
                scope, receive, send
            )
            return
        await self.sessions.handle_request(scope, receive, send)
