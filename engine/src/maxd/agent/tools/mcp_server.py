"""Authenticated, stateless Streamable HTTP for the local Claude process."""

from __future__ import annotations

import asyncio
import base64
import logging
from pathlib import Path
from time import perf_counter
from typing import cast

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.steering import owner_steering_block
from maxd.agent.tools.progress_watch import observed_result, stop_refusal
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.browser.service import BrowserService
from maxd.diagnostics.current import write_line
from maxd.diagnostics.lines import ToolStep
from maxd.store.chat_queue import claim_steered_messages

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"
MEMORY_MCP_PATH = "/mcp/memory-tidy"
_RUN_STATE = "max_run_context"
#: Tools that draw something for the owner. They must run alone in a model
#: step, so a card never shows results another running tool has not returned.
ITEM_TOOLS = frozenset({"present_items", "ask_owner", "request_secret"})
#: Tools whose full definition loads into the prompt at run start (task 343):
#: the browser and memory tools, asking and presenting to the owner, and
#: looking at the Mac. Every other served tool stays deferred behind the CLI's
#: ``ToolSearch`` lookup, which returns its full schema before the first call;
#: the handlers are unchanged, so a deferred tool is callable exactly as before.
CORE_TOOLS = frozenset(
    {
        "ask_owner",
        "browser_navigate",
        "browser_look",
        "browser_find",
        "browser_act",
        "browser_check",
        "browser_upload",
        "browser_screenshot",
        "desktop_look",
        "memory_write",
        "memory_append",
        "memory_recall",
        "present_items",
    }
)


def _sink_step(
    run_id: str, registry: ToolRegistry, name: str, result: ToolResult, started: float
) -> None:
    """One ``tool_step`` line per call; a name the registry does not know is ``external``."""
    tool = name if name in {spec.name for spec in registry.specs} else "external"
    write_line(
        ToolStep(
            run_id,
            tool,
            "error" if result.is_error else "ok",
            round((perf_counter() - started) * 1000, 3),
            None,
        )
    )


class LocalMcp:
    def __init__(
        self,
        browser: BrowserService,
        registry: ToolRegistry,
        tokens: RunTokens,
        steering_database: Path | None = None,
    ) -> None:
        """``steering_database`` is the store owner steering claims from
        (task 340): the chat endpoint passes it, so a queued owner message
        joins the running run at its next tool boundary. The memory-tidy
        endpoint passes nothing and can never steer."""
        self.browser = browser
        self.tokens = tokens
        self.steering_database = steering_database
        server: Server = Server("max")

        @server.list_tools()
        async def list_tools() -> list[types.Tool]:
            return [
                types.Tool(
                    name=spec.name,
                    description=spec.description,
                    inputSchema=spec.input_schema,
                    # Claude Code reads this _meta key: a core tool loads upfront,
                    # the rest stay deferred until ToolSearch loads them. A client
                    # that does not know the key simply ignores it.
                    _meta=({"anthropic/alwaysLoad": True} if spec.name in CORE_TOOLS else None),
                )
                for spec in registry.specs
            ]

        @server.call_tool(validate_input=False)
        async def call_tool(name: str, arguments: dict[str, object]) -> types.CallToolResult:
            request = server.request_context.request
            run = request.scope.get("state", {}).get(_RUN_STATE) if request is not None else None
            if not isinstance(run, RunContext):
                return types.CallToolResult(
                    content=[
                        types.TextContent(type="text", text="Run authentication is required.")
                    ],
                    isError=True,
                )
            # A run the progress watchdog stopped runs no more tools; the
            # refusal repeats the reason until the stream ends the run.
            started = perf_counter()
            refusal = stop_refusal(run)
            if refusal is not None:
                result = refusal
                _sink_step(run.run_id, registry, name, result, started)
            else:
                # Count this call so an item tool can tell whether another
                # tool is still running in the same model step (the
                # drawn-too-early rule).
                alongside = run.activity.begin()
                result = ToolResult("", True)
                try:
                    result = (
                        ToolResult("draw it from the results", True)
                        if name in ITEM_TOOLS and alongside
                        else await registry.call(run, name, cast(JsonObject, arguments))
                    )
                finally:
                    run.activity.end()
                    _sink_step(run.run_id, registry, name, result, started)
                result = observed_result(run, name, cast(JsonObject, arguments), result)
            content: list[types.ContentBlock] = [types.TextContent(type="text", text=result.text)]
            content.extend(
                types.ImageContent(
                    type="image",
                    data=base64.b64encode(image.data).decode(),
                    mimeType=image.mime_type,
                )
                for image in result.images
            )
            note = await self._steering_note(run)
            if note is not None:
                content.append(types.TextContent(type="text", text=note))
            return types.CallToolResult(content=content, isError=result.is_error)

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

    async def _steering_note(self, run: RunContext) -> str | None:
        """The owner-steering block for this tool boundary, if any (task 340).

        The claim is atomic in the store, so of parallel tool calls
        exactly one result carries the notes. A claim that fails is
        logged and skipped: the tool result stands, the messages stay
        queued, and their runs start next as they did before steering.
        """
        if self.steering_database is None or run.schedule_id is not None:
            return None
        try:
            steered = await asyncio.to_thread(
                claim_steered_messages, self.steering_database, run.run_id
            )
        except Exception:
            logger.exception("owner_steering_claim_failed", extra={"run_id": run.run_id})
            return None
        if not steered:
            return None
        return owner_steering_block([message.text for message in steered])

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        source = scope.get("client")
        if not source or source[0] != "127.0.0.1":
            await Response(status_code=403)(scope, receive, send)
            return
        values = Headers(scope=scope).getlist("authorization")
        run = (
            self.tokens.resolve(values[0][7:])
            if len(values) == 1 and values[0].startswith("Bearer ")
            else None
        )
        if run is None:
            await Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})(
                scope, receive, send
            )
            return
        # The SDK carries this HTTP request through its per-call RequestContext.
        # Do not mutate lifespan state or stash the current run on the server.
        state = cast(dict[str, object], scope.get("state", {}))
        scoped = {**scope, "state": {**state, _RUN_STATE: run}}
        await self.sessions.handle_request(scoped, receive, send)
