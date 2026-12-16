"""A run without a model: one instant command through the run's own tools.

Admission (``admission.py``) already decided this owner turn may skip
the model. This provider implements the ``Provider.stream`` contract
with no model call: it yields the ``ToolCall`` first, so the run stream
names the call before dispatch waits for that name, then makes the same
``desktop_look``/``desktop_act`` MCP call the Claude CLI would make,
with the provider call id in the MCP ``_meta``. Gate, taint, tool steps
and refusals are therefore exactly the CLI call's; nothing here calls
native input directly.

A chord takes no ``desktop_look`` of its own, so the taint rule is
untouched. Its ``desktop_act`` holds the live front app inside the
desktop layer and refuses Max itself, a terminal, a script editor or a
code editor before any key is sent; the reply names the app from the
front application's metadata, which ``desktop_act`` leaves in the run's
:class:`FrontAppNote`, never from screen content. A click, fill or
scroll (task 697) does a look, then a ``desktop_search`` over the full
window in this run, and acts only on the one element
``resolve.match_ax`` names uniquely. A miss there is the one fallback:
no instant step has run yet, so the message goes to the normal model
provider in this same run. Every other resolve failure or refusal ends
the run with that message; the model is never started after an instant
step, and nothing replays.
SOUL.md and MEMORY.md standing rules reach only the model, so they do
not reach this path; the ``instant_commands`` setting turns it off.
"""

import json
from collections.abc import AsyncIterator
from uuid import uuid4

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, TextContent

from maxd.agent.gate.vocabulary import INSTANT_REFUSED_BUNDLE_IDS
from maxd.agent.instant.grammar import InstantIntent
from maxd.agent.instant.resolve import Candidate, match_ax, parse_search, query_parts, scroll_area
from maxd.agent.run_context import FrontAppNote
from maxd.agent.tools.mcp_server import PROVIDER_CALL_ID_META
from maxd.desktop.types import MAX_BUNDLE_IDS
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    Provider,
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
_ELEMENT_REPLIES: dict[str, tuple[str, str]] = {
    "click": ('Clicked "{element}" ({role}) in {app}.',
              '{app} içinde "{element}" ({role}) öğesine tıklandı.'),
    "fill": ('Filled "{element}" ({role}) in {app}.',
             '{app} içinde "{element}" ({role}) alanı dolduruldu.'),
    "scroll_down": ("Scrolled down in {app}.", "{app} içinde aşağı kaydırıldı."),
    "scroll_up": ("Scrolled up in {app}.", "{app} içinde yukarı kaydırıldı."),
}  # fmt: skip
_ELEMENT_KINDS = frozenset(_ELEMENT_REPLIES)
_REFUSED = ("I won't run an instant command in {app}.", "{app} içinde anlık komut çalıştırmam.")
_UNNAMED = ("I couldn't name one element for that.", "Bunun için tek bir öğe bulamadım.")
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
    """Streams one admitted instant command; ``locale`` picks EN or TR.

    ``fallback`` is the model provider an element miss falls back to (task 697),
    or None for every kind that never does."""

    def __init__(
        self, intent: InstantIntent, locale: str, front: FrontAppNote, fallback: Provider | None
    ) -> None:
        self._intent = intent
        self._front = front
        self._turkish = locale.lower().startswith("tr")
        self._fallback = fallback

    def _reply(self, pair: tuple[str, str], **fields: str) -> TextDelta:
        return TextDelta(pair[1 if self._turkish else 0].format(**fields))

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        # The history and system prompt are only for the one fallback:
        # an element miss before any instant step (task 697).
        if mcp is None:
            yield self._reply(_FAILED, reason="desktop tools are not available")
            yield Done()
            return
        pending: str | None = None
        reply: TextDelta | None = None
        candidate: Candidate | None = None
        to_model = False
        try:
            app = self._intent.text
            if self._intent.kind in _ELEMENT_KINDS:
                call_id = f"instant-{uuid4().hex[:12]}-look"
                yield ToolCall(call_id, "desktop_look", json.dumps({}))
                pending = call_id
                look = await self._call(mcp, "desktop_look", {}, call_id)
                pending = None
                text = _result_text(look)
                yield ToolResult(call_id, text, look.is_error)
                app = _looked_app(text)
                if look.is_error or app is None:
                    reply = self._reply(_FAILED, reason=text or "the front app is unknown")
                elif app.casefold() in INSTANT_REFUSED_BUNDLE_IDS or app in MAX_BUNDLE_IDS:
                    reply = self._reply(_REFUSED, app=_app_name(app))
            if reply is None and self._intent.kind in _ELEMENT_KINDS and app is not None:
                query = ("scrollarea" if self._intent.kind.startswith("scroll")
                         else query_parts(self._intent.text or "")[0])  # fmt: skip
                arguments: dict[str, object] = {"app": app, "query": query}
                call_id = f"instant-{uuid4().hex[:12]}-search"
                yield ToolCall(call_id, "desktop_search", json.dumps(arguments))
                pending = call_id
                found = await self._call(mcp, "desktop_search", arguments, call_id)
                pending = None
                text = _result_text(found)
                yield ToolResult(call_id, text, found.is_error)
                if found.is_error:
                    reply = self._reply(_FAILED, reason=text)
                else:
                    candidates = parse_search(text)
                    candidate = (scroll_area(candidates)
                                 if self._intent.kind.startswith("scroll")
                                 else match_ax(candidates, self._intent.text or ""))  # fmt: skip
                    to_model = candidate is None
            if reply is None and not to_model:
                arguments = self._act_arguments(candidate)
                call_id = f"instant-{uuid4().hex[:12]}-act"
                yield ToolCall(call_id, "desktop_act", json.dumps(arguments))
                pending = call_id
                result = await self._call(mcp, "desktop_act", arguments, call_id)
                pending = None
                text = _result_text(result)
                yield ToolResult(call_id, text, result.is_error)
                if self._intent.keys is not None:
                    app = self._front.name
                if result.is_error:
                    reply = self._reply(_FAILED, reason=text)
                elif app is None:
                    reply = self._reply(_FAILED, reason="the front app is unknown")
                elif candidate is not None:
                    reply = self._reply(_ELEMENT_REPLIES[self._intent.kind],
                                        element=candidate.name, role=candidate.role,
                                        app=_app_name(app))  # fmt: skip
                else:
                    reply = self._reply(_REPLIES[self._intent.kind], app=_app_name(app))
        except Exception as error:
            # No fallback after a step: a transport failure ends the run
            # with the message, never by starting the model in it.
            if pending is not None:
                yield ToolResult(pending, "instant call failed", True)
            reply = self._reply(
                _FAILED, reason=f"the desktop tools did not answer ({type(error).__name__})"
            )
        if to_model and reply is None:
            if self._fallback is None:
                yield self._reply(_UNNAMED)
                yield Done()
                return
            async for event in self._fallback.stream(messages, system_prompt, mcp, choice):
                yield event
            return
        assert reply is not None
        yield reply
        yield Done()

    @staticmethod
    async def _call(
        mcp: McpConnection, name: str, arguments: dict[str, object], call_id: str
    ) -> CallToolResult:
        """One MCP call in its own session: the stream yields between
        calls, and a session must not be held across those yields."""
        async with (
            httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {mcp.token}"},
                timeout=httpx2.Timeout(30.0, read=300.0),
                trust_env=False,
            ) as http,
            streamable_http_client(mcp.url, http_client=http) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            return await session.call_tool(name, arguments, meta={PROVIDER_CALL_ID_META: call_id})

    def _act_arguments(self, candidate: Candidate | None) -> dict[str, object]:
        intent = self._intent
        if candidate is not None:
            if intent.kind == "click":
                step: dict[str, object] = {"action": "click", "ref": candidate.ref}
            elif intent.kind == "fill":
                step = {"action": "type", "ref": candidate.ref, "text": intent.value}
            else:  # scroll: a wheel delta, negative scrolls the page down
                delta = -600 if intent.kind == "scroll_down" else 600
                step = {"action": "scroll", "ref": candidate.ref, "delta": delta}
            return {"steps": [step]}
        if intent.keys is not None:
            chord = "+".join(_CHORD_NAMES.get(key, key) for key in intent.keys)
            return {"steps": [{"action": "key_combo", "key": chord}]}
        return {"steps": [{"action": intent.kind, "app": intent.text}]}
