"""A run without a model: one instant command through the run's own tools.

Admission (``admission.py``) already decided this owner turn may skip
the model. This provider implements the ``Provider.stream`` contract
with no model call: it yields the ``ToolCall`` first, so the run stream
names the call before dispatch waits for that name, then makes the same
``desktop_look``/``desktop_act`` MCP call the Claude CLI would make,
with the provider call id in the MCP ``_meta``. Gate, taint, tool steps
and refusals are therefore exactly the CLI call's; nothing here calls
native input directly.

A chord first looks at the live front app in this same run and acts
only on what that look named: Max itself, a terminal, a script editor
and a code editor are refused before any act, and the reply names the
app. A resolve failure or a refusal ends the run with that message;
the model is never started in the same run (no fallback, no replay).
SOUL.md and MEMORY.md standing rules reach only the model, so they do
not reach this path; the ``instant_commands`` setting turns it off.
"""

import json
from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, TextContent

from maxd.agent.gate.vocabulary import INSTANT_REFUSED_BUNDLE_IDS
from maxd.agent.instant.grammar import InstantIntent
from maxd.agent.tools.mcp_server import PROVIDER_CALL_ID_META
from maxd.desktop.types import MAX_BUNDLE_IDS
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    ProviderEvent,
    TextDelta,
    ToolCall,
    ToolResult,
)

#: Grammar modifier names as a ``key_combo`` step spells them.
_CHORD_NAMES = {"control": "ctrl", "cmd": "cmd", "shift": "shift", "alt": "alt"}

#: Short replies per kind, English then Turkish; ``{app}`` names the app.
_REPLIES: dict[str, tuple[str, str]] = {
    "open": ("Opened {app}.", "{app} açıldı."),
    "focus": ("Brought {app} to the front.", "{app} öne getirildi."),
    "next_tab": ("Next tab in {app}.", "{app} içinde sonraki sekmeye geçildi."),
    "previous_tab": ("Previous tab in {app}.", "{app} içinde önceki sekmeye geçildi."),
    "new_tab": ("New tab in {app}.", "{app} içinde yeni sekme açıldı."),
    "zoom_in": ("Zoomed in in {app}.", "{app} içinde yakınlaştırıldı."),
    "zoom_out": ("Zoomed out in {app}.", "{app} içinde uzaklaştırıldı."),
}
_REFUSED = ("I won't run an instant command in {app}.", "{app} içinde anlık komut çalıştırmam.")
_FAILED = ("That didn't work: {reason}", "Olmadı: {reason}")


def _app_name(app: str) -> str:
    """The app as the reply names it: a bundle id's last part, else itself."""
    return app.rsplit(".", 1)[-1] if app.count(".") >= 2 else app


def _result_text(result: CallToolResult) -> str:
    return "\n".join(item.text for item in result.content if isinstance(item, TextContent))


def _looked_app(text: str) -> str | None:
    """The bundle a ``desktop_look`` result names on its ``App:`` line."""
    first = text.splitlines()[0] if text else ""
    return first.removeprefix("App: ").strip() or None if first.startswith("App: ") else None


class InstantProvider:
    """Streams one admitted instant command; ``locale`` picks EN or TR."""

    def __init__(self, intent: InstantIntent, locale: str = "en") -> None:
        self._intent = intent
        self._turkish = locale.lower().startswith("tr")

    def _reply(self, pair: tuple[str, str], **fields: str) -> TextDelta:
        return TextDelta(pair[1 if self._turkish else 0].format(**fields))

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        # No history, no system prompt, no model choice: admission and
        # the grammar already fixed everything this run does.
        del messages, system_prompt, choice
        if mcp is None:
            yield self._reply(_FAILED, reason="desktop tools are not available")
            yield Done()
            return
        pending: str | None = None
        reply: TextDelta | None = None
        try:
            app = self._intent.text
            if self._intent.keys is not None:
                call_id = f"instant-{uuid4().hex[:12]}-look"
                yield ToolCall(call_id, "desktop_look", json.dumps({}))
                pending = call_id
                look = await self._call(mcp, "desktop_look", {}, call_id)
                pending = None
                text = _result_text(look)
                yield ToolResult(call_id, text, bool(look.isError))
                app = _looked_app(text)
                if look.isError or app is None:
                    reply = self._reply(_FAILED, reason=text or "the front app is unknown")
                elif app.casefold() in INSTANT_REFUSED_BUNDLE_IDS or app in MAX_BUNDLE_IDS:
                    reply = self._reply(_REFUSED, app=_app_name(app))
            if reply is None:
                arguments = self._act_arguments()
                call_id = f"instant-{uuid4().hex[:12]}-act"
                yield ToolCall(call_id, "desktop_act", json.dumps(arguments))
                pending = call_id
                result = await self._call(mcp, "desktop_act", arguments, call_id)
                pending = None
                text = _result_text(result)
                yield ToolResult(call_id, text, bool(result.isError))
                reply = (
                    self._reply(_FAILED, reason=text)
                    if result.isError
                    else self._reply(_REPLIES[self._intent.kind], app=_app_name(app or ""))
                )
        except Exception as error:
            # No fallback: a transport failure ends the run with the
            # message, never by starting the model in the same run.
            if pending is not None:
                yield ToolResult(pending, "instant call failed", True)
            reply = self._reply(
                _FAILED, reason=f"the desktop tools did not answer ({type(error).__name__})"
            )
        yield reply
        yield Done()

    @staticmethod
    async def _call(
        mcp: McpConnection, name: str, arguments: dict[str, object], call_id: str
    ) -> CallToolResult:
        """One MCP call in its own session: the stream yields between
        calls, and a session must not be held across those yields."""
        async with (
            httpx.AsyncClient(
                headers={"Authorization": f"Bearer {mcp.token}"},
                timeout=httpx.Timeout(30.0, read=300.0),
                trust_env=False,
            ) as http,
            streamable_http_client(mcp.url, http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            return await session.call_tool(name, arguments, meta={PROVIDER_CALL_ID_META: call_id})

    def _act_arguments(self) -> dict[str, object]:
        intent = self._intent
        if intent.keys is not None:
            chord = "+".join(_CHORD_NAMES.get(key, key) for key in intent.keys)
            return {"steps": [{"action": "key_combo", "key": chord}]}
        return {"steps": [{"action": intent.kind, "app": intent.text}]}
