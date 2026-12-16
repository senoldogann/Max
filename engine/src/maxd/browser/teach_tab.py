"""A dedicated tab's isolated listener, never a browser run or a model tool."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import cast
from uuid import uuid4

from playwright.async_api import CDPSession, Frame, Page
from playwright.async_api import Error as PlaywrightError
from pydantic import ValidationError

from maxd.agent.local_time import system_locale
from maxd.browser.cdp import cdp_on
from maxd.browser.replay_recipe import ReplayStep
from maxd.browser.teach_recording import TeachDraft, TeachIssue, TeachPhase
from maxd.browser.teach_script import TEACH_SCRIPT
from maxd.json_types import JsonObject
from maxd.local_network import is_engine_url

_LOG = logging.getLogger(__name__)
_BINDING = "__maxTeachReport"
_MAX_PAYLOAD = 128
_CLOSE_SECONDS = 2
type _Send = Callable[[str, JsonObject], Awaitable[JsonObject]]


class TeachTab:
    """One observer over one page. An ended observer can't accept a stale callback."""

    def __init__(
        self,
        page: Page,
        cdp: CDPSession,
        draft: TeachDraft,
        on_change: Callable[[], None],
        engine_ports: frozenset[int],
    ) -> None:
        self.page = page
        self.cdp = cdp
        self._send = cast(_Send, cdp.send)
        self.draft = draft
        self._on_change = on_change
        self._engine_ports = engine_ports
        self._arm_task: asyncio.Task[None] | None = None
        self._armed_context: int | None = None
        self._world = "max-teach-" + uuid4().hex
        self._frame: str | None = None
        self._context: int | None = None
        self._document_url: str | None = None
        self._script: str | None = None
        self._live = True

    async def start(self) -> None:
        await self._send("Page.enable", {})
        tree = await self._send("Page.getFrameTree", {})
        frame = cast(JsonObject, cast(JsonObject, tree["frameTree"])["frame"])
        self._frame = cast(str, frame["id"])
        cdp_on(self.cdp, "Runtime.executionContextCreated", self._created)
        cdp_on(self.cdp, "Runtime.executionContextDestroyed", self._destroyed)
        cdp_on(self.cdp, "Runtime.executionContextsCleared", self._cleared)
        cdp_on(self.cdp, "Runtime.bindingCalled", self._reported)
        self.page.on("framenavigated", self._navigated)
        self.page.on("frameattached", self._nested)
        self.page.on("popup", self._popup)
        self.page.on("download", self._download)
        self.page.on("close", self._interrupted)
        self.page.on("crash", self._interrupted)
        await self._send("Runtime.enable", {})
        await self._send(
            "Runtime.addBinding", {"name": _BINDING, "executionContextName": self._world}
        )
        script = await self._send(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": TEACH_SCRIPT, "worldName": self._world, "runImmediately": True},
        )
        self._script = cast(str, script["identifier"])
        self._navigated(self.page.main_frame)
        if any(frame is not self.page.main_frame for frame in self.page.frames):
            self._fail(TeachIssue.FRAME)

    def _created(self, packet: JsonObject) -> None:
        context = packet.get("context")
        if not isinstance(context, dict) or context.get("name") != self._world:
            return
        aux, identity = context.get("auxData"), context.get("id")
        if not isinstance(aux, dict) or aux.get("frameId") != self._frame:
            return
        if type(identity) is int:
            self._context = identity
            self._maybe_arm()

    def _destroyed(self, packet: JsonObject) -> None:
        if packet.get("executionContextId") == self._context:
            self._cleared()

    def _cleared(self, *_: object) -> None:
        self._context = None
        if self._armed_context is not None:
            self._fail(TeachIssue.INTERRUPTED)

    def _navigated(self, frame: Frame) -> None:
        if not self._live or frame is not self.page.main_frame:
            return
        url = frame.url
        if url == "about:blank" and self._document_url is None:
            return
        # A later full navigation cannot be attributed to an event from its
        # destroyed document. Stop, rather than guess or save the prefix.
        if self._document_url is not None:
            self._fail(TeachIssue.ADDRESS)
            return
        if is_engine_url(url, self._engine_ports):
            self._fail(TeachIssue.ADDRESS)
            return
        self._document_url = url
        self.draft.opened(url)
        self._maybe_arm()
        self._on_change()

    def _maybe_arm(self) -> None:
        context, url = self._context, self._document_url
        if (
            not self._live
            or self._arm_task is not None
            or self.draft.phase is not TeachPhase.RECORDING
            or context is None
            or url is None
        ):
            return
        self._arm_task = asyncio.create_task(self._arm(context, url))

    async def _arm(self, context: int, url: str) -> None:
        if not self._live or self.draft.phase is not TeachPhase.RECORDING:
            return
        if context != self._context:
            self._fail(TeachIssue.INTERRUPTED)
            return
        notice = (
            "Max adımları kaydediyor. Max’ten durdurabilirsin."
            if system_locale().split("-")[0] == "tr"
            else "Max is recording actions. Stop in Max."
        )
        self._armed_context = context
        arguments = f"{json.dumps(url)}, {json.dumps(notice)}"
        try:
            async with asyncio.timeout(_CLOSE_SECONDS):
                result = await self._send(
                    "Runtime.evaluate",
                    {
                        "contextId": context,
                        "expression": f"globalThis.__maxTeachArm({arguments})",
                        "returnByValue": True,
                    },
                )
            value = result.get("result")
            if (
                context != self._context
                or not isinstance(value, dict)
                or value.get("value") is not True
            ):
                self._fail(TeachIssue.INTERRUPTED)
        except (TimeoutError, PlaywrightError):
            self._fail(TeachIssue.INTERRUPTED)

    def _reported(self, packet: JsonObject) -> None:
        if not self._live or self.draft.phase is not TeachPhase.RECORDING:
            return
        if (
            packet.get("name") != _BINDING
            or self._context is None
            or self._armed_context != self._context
            or packet.get("executionContextId") != self._context
        ):
            return
        payload = packet.get("payload")
        if not isinstance(payload, str) or len(payload) > _MAX_PAYLOAD:
            self._fail(TeachIssue.AMBIGUOUS)
            return
        self._accept(payload)

    def _accept(self, payload: str) -> None:
        try:
            event = json.loads(payload)
            if set(event) == {"issue"}:
                self._fail(TeachIssue(event["issue"]))
                return
            if set(event) != {"action", "target"} or event["action"] != "click":
                raise ValueError("unexpected teach event")
            step = ReplayStep.model_validate(event)
        except (ValueError, TypeError, ValidationError, KeyError):
            self._fail(TeachIssue.AMBIGUOUS)
            return
        url = self.page.url
        if url != self._document_url:
            self._fail(TeachIssue.ADDRESS)
            return
        self.draft.observed(url, url, step)
        self._on_change()

    def _fail(self, issue: TeachIssue) -> None:
        if self._live:
            self.draft.unsupported(issue)
            self._on_change()

    def _nested(self, frame: Frame) -> None:
        if frame is not self.page.main_frame:
            self._fail(TeachIssue.FRAME)

    def _popup(self, *_: object) -> None:
        self._fail(TeachIssue.POPUP)

    def _download(self, *_: object) -> None:
        self._fail(TeachIssue.AMBIGUOUS)

    def _interrupted(self, *_: object) -> None:
        self._fail(TeachIssue.INTERRUPTED)

    async def finish(self) -> None:
        """Seal the listener, flush events accepted before Stop, then detach."""
        try:
            if self._context is not None and self.draft.phase is TeachPhase.RECORDING:
                async with asyncio.timeout(_CLOSE_SECONDS):
                    result = await self._send(
                        "Runtime.evaluate",
                        {
                            "contextId": self._context,
                            "expression": "globalThis.__maxTeachFinish()",
                            "awaitPromise": True,
                        },
                    )
                if "exceptionDetails" in result:
                    self.draft.unsupported(TeachIssue.INTERRUPTED)
        except (TimeoutError, PlaywrightError):
            self.draft.unsupported(TeachIssue.INTERRUPTED)
        finally:
            await self.close()

    async def close(self) -> None:
        """Invalidate callbacks first; retire instrumentation without closing the owner's page."""
        if not self._live:
            return
        self._live = False
        if self._arm_task is not None:
            self._arm_task.cancel()
            await asyncio.gather(self._arm_task, return_exceptions=True)
        for event, handler in (
            ("framenavigated", self._navigated),
            ("frameattached", self._nested),
            ("popup", self._popup),
            ("download", self._download),
            ("close", self._interrupted),
            ("crash", self._interrupted),
        ):
            self.page.remove_listener(event, handler)
        try:
            async with asyncio.timeout(_CLOSE_SECONDS):
                with suppress(PlaywrightError):
                    if self._script is not None:
                        await self._send(
                            "Page.removeScriptToEvaluateOnNewDocument", {"identifier": self._script}
                        )
                    if self._context is not None:
                        await self._send(
                            "Runtime.evaluate",
                            {
                                "contextId": self._context,
                                "expression": "globalThis.__maxTeachStop?.()",
                            },
                        )
                    await self._send("Runtime.removeBinding", {"name": _BINDING})
        except TimeoutError:
            _LOG.warning("teach_tab_cleanup_timeout")
        finally:
            try:
                async with asyncio.timeout(_CLOSE_SECONDS):
                    with suppress(PlaywrightError):
                        await self.cdp.detach()
            except TimeoutError:
                _LOG.warning("teach_tab_detach_timeout")
