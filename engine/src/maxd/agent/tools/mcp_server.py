"""Authenticated, stateless Streamable HTTP for the local Claude process."""

from __future__ import annotations

import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any, cast

from mcp import types
from mcp.server import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from maxd.agent.run_context import RunActivity, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.steering import owner_steering_block
from maxd.agent.tools.dispatch import dispatch_tool
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.agent.tools.schedule_actions import ScheduledActions
from maxd.browser.service import BrowserService
from maxd.live.handoff import OwnerControl
from maxd.store.chat_steering import SteeredMessage, claim_steered_messages
from maxd.store.reply_quotes import steered_prompt_texts

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"
MEMORY_MCP_PATH = "/mcp/memory-tidy"
_RUN_STATE = "max_run_context"
#: The ``_meta`` key Claude Code puts the call's ``tool_use`` id under.
PROVIDER_CALL_ID_META = "claudecode/toolUseId"
#: Tools whose full definition loads into the prompt at run start (task 343):
#: the browser and memory tools, asking and presenting to the owner, and
#: looking at, searching and acting on the Mac (task 354: a search behind
#: ToolSearch would cost the extra model turn it exists to save; ``desktop_act``
#: since task 628: deferring it cost every desktop run a ToolSearch turn), and
#: ``web_search`` (task 351), which replaced the CLI's own search that was always
#: loaded. Every other served tool stays deferred behind the CLI's ``ToolSearch``
#: lookup, which returns its full schema before the first call; the handlers are
#: unchanged, so a deferred tool is callable exactly as before.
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
        "desktop_search",
        "desktop_point",
        "desktop_act",
        "memory_write",
        "memory_append",
        "memory_edit",
        "memory_recall",
        "present_items",
        "web_search",
    }
)


async def _steered_texts(database: Path, steered: list[SteeredMessage]) -> list[str]:
    """The steered messages' words, a reply's with its quote (task 641).

    Found by the recheck of PR #569. The messages are already claimed, so
    a read that fails still delivers their raw words, logged.
    """
    ids = [message.message_id for message in steered]
    try:
        return await asyncio.to_thread(
            steered_prompt_texts, database, steered[0].conversation_id, ids
        )
    except Exception:
        logger.exception("owner_steering_quote_failed", extra={"run_id": steered[0].run_id})
        return [message.text for message in steered]


def takes_owner_steering(activity: RunActivity, call_id: str | None) -> bool:
    """Whether this call's result may carry queued owner messages.

    Only the main agent's calls take steering (review 529 r3, N2), and only
    while the run still reads its stream: after a terminal tool (``ask_owner``)
    or a watchdog stop the run discards what follows, so a claim there would
    mark the queued run done and its words would reach no reply (task 742).
    Left queued, it starts next as its own run.
    """
    if activity.turn_ended() or activity.stop_reason() is not None:
        return False
    return activity.made_by_main_agent(call_id)


def _provider_call_id(ctx: ServerRequestContext[Any, Any]) -> str | None:
    """The CLI's id for this call, from the request's ``_meta`` (task 547).

    Claude Code sends ``claudecode/toolUseId``: the ``tool_use`` id the
    stream shows, which is how a sub-agent's call is told from the main
    agent's. A call without one is the main agent's only in a run that
    starts no sub-agents; dispatch refuses it in one that does (review 529
    r4, M1).
    """
    meta = cast("Mapping[str, object] | None", ctx.meta)
    value = meta.get(PROVIDER_CALL_ID_META) if meta is not None else None
    return value if isinstance(value, str) and 0 < len(value) <= 200 else None


def _run_from_context(ctx: ServerRequestContext[Any, Any]) -> RunContext | None:
    """The authenticated run the ASGI scope gives this MCP request."""
    request = cast("Request | None", ctx.request)
    if request is None:
        return None
    state = cast("Mapping[str, object] | None", request.scope.get("state"))
    run = state.get(_RUN_STATE) if state is not None else None
    return run if isinstance(run, RunContext) else None


def _result_content(result: ToolResult) -> list[types.ContentBlock]:
    """A call's result as MCP content: its text, then each image the model can see."""
    content: list[types.ContentBlock] = [types.TextContent(type="text", text=result.text)]
    content.extend(
        types.ImageContent(
            type="image",
            data=base64.b64encode(image.data).decode(),
            mime_type=image.mime_type,
        )
        for image in result.images
    )
    return content


def _tool_server(
    registry: ToolRegistry,
    steering_note: Callable[[RunContext], Awaitable[str | None]],
    control: OwnerControl,
) -> Server:
    """The MCP server listing and calling the registry's tools."""

    async def list_tools(
        ctx: ServerRequestContext[Any, Any],
        params: types.PaginatedRequestParams | None,
    ) -> types.ListToolsResult:
        del ctx, params
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=spec.name,
                    description=spec.description,
                    input_schema=spec.input_schema,
                    # Claude Code reads this _meta key: a core tool loads upfront,
                    # the rest stay deferred until ToolSearch loads them. A client
                    # that does not know the key simply ignores it.
                    _meta=({"anthropic/alwaysLoad": True} if spec.name in CORE_TOOLS else None),
                )
                for spec in registry.specs
            ]
        )

    async def call_tool(
        ctx: ServerRequestContext[Any, Any],
        params: types.CallToolRequestParams,
    ) -> types.CallToolResult:
        run = _run_from_context(ctx)
        if run is None:
            return types.CallToolResult(
                content=[types.TextContent(type="text", text="Run authentication is required.")],
                is_error=True,
            )
        call_id = _provider_call_id(ctx)
        arguments = cast(JsonObject, params.arguments or {})
        result = await dispatch_tool(run, registry, params.name, arguments, control, call_id)
        content = _result_content(result)
        # Dispatch has waited for the stream to name the call's agent, so the
        # ledger is settled; a sub-agent's call or one that ended the run
        # leaves the owner's messages queued.
        steers = takes_owner_steering(run.activity, call_id)
        note = await steering_note(run) if steers else None
        if note is not None:
            content.append(types.TextContent(type="text", text=note))
        return types.CallToolResult(content=content, is_error=result.is_error)

    return Server("max", on_list_tools=list_tools, on_call_tool=call_tool)


class LocalMcp:
    def __init__(
        self,
        browser: BrowserService,
        registry: ToolRegistry,
        tokens: RunTokens,
        *,
        scheduled_actions: ScheduledActions | None = None,
        steering_database: Path | None = None,
    ) -> None:
        """``steering_database`` is the store owner steering claims from
        (task 340): the chat endpoint passes it, so a queued owner message
        joins the running run at its next tool boundary. The memory-tidy
        endpoint passes nothing and can never steer."""
        self.scheduled_actions = scheduled_actions
        self.browser = browser
        self.tokens = tokens
        self.steering_database = steering_database
        self.sessions = StreamableHTTPSessionManager(
            app=_tool_server(registry, self._steering_note, browser.owner_control),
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
        database = self.steering_database
        if database is None or run.schedule_id is not None or run.instant:
            # An instant run has no model to steer (task 691): the queued
            # message stays queued and starts its own run next.
            return None
        try:
            steered = await asyncio.to_thread(claim_steered_messages, database, run.run_id)
        except Exception:
            logger.exception("owner_steering_claim_failed", extra={"run_id": run.run_id})
            return None
        if not steered:
            return None
        return owner_steering_block(await _steered_texts(database, steered))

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
