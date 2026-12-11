"""Browser tools, each on the calling run's own tab, with a gate before actions."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import cast
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.action_identity import TARGET_CHANGED, ActionIdentity
from maxd.agent.gate.classifier import classify
from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser_failures import closed_hint, log_browser_failure
from maxd.agent.tools.gate import Gate, GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.agent.tools.targets import RISKY_BATCH, classifier_target, risky_batch
from maxd.browser.driver import (
    BrowserDriverError,
    CheckRefusedError,
    Reading,
    Step,
    front_check,
    render_check,
)
from maxd.browser.service import BrowserService
from maxd.browser.snapshot import VIEW_BUDGET_CHARS
from maxd.browser.view import BrowserView
from maxd.local_network import is_engine_url

_LOG = logging.getLogger(__name__)

_ENGINE_PAGE = "Max does not open or read its own engine's pages."


class _NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Navigate(_NoArguments):
    url: str = Field(min_length=1, max_length=4096)


class _Find(_NoArguments):
    text: str = Field(min_length=1, max_length=500)


class _Act(_NoArguments):
    steps: list[Step] = Field(min_length=1, max_length=10)


class _Check(_NoArguments):
    timeout_s: float = Field(default=30.0, ge=1.0, le=120.0)


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def _validate_url(url: str) -> bool:
    if "\\" in url or any(ord(char) < 33 for char in url):
        return False
    try:
        split = urlsplit(url)
        _ = split.port
        return (
            split.scheme in {"http", "https"}
            and bool(split.hostname)
            and split.username is None
            and split.password is None
        )
    except ValueError:
        return False


def _result(text: str) -> ToolResult:
    initial = text.split("\n<", 1)[0]
    return ToolResult(text, text.startswith("error [") or ": error [" in initial)


@dataclass(frozen=True, slots=True)
class _Plan:
    epoch: int
    targets: tuple[ToolTarget, ...]
    identities: tuple[ActionIdentity, ...]


def _changed() -> ToolResult:
    return ToolResult(TARGET_CHANGED, True)


class BrowserTools:
    def __init__(self, browser: BrowserService, gate: Gate) -> None:
        self._browser = browser
        self._gate = gate

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "browser_navigate",
                        "Open a web page in the run's tab and read it. Prefer the site's home "
                        "page or a search result over a guessed deep URL, then click through "
                        "its menus. An Access Denied or block page comes from the site: try its "
                        "menus, another page, or another source.",
                        _Navigate,
                    ),
                    self.navigate,
                ),
                (
                    _spec(
                        "browser_look",
                        f"Read the current page in the run's tab ({VIEW_BUDGET_CHARS:,} "
                        "characters; '# truncated' means scroll with browser_act, then look "
                        "again). Use browser_find to search the whole page for text, a control, "
                        "or a link.",
                        _NoArguments,
                    ),
                    self.look,
                ),
                (
                    _spec(
                        "browser_find",
                        "Search the whole current page for text: matching lines with their "
                        "refs and matching links with absolute URLs, up to 30 each. Use it "
                        "when the view is truncated or the control you need is not in it.",
                        _Find,
                    ),
                    self.find,
                ),
                (
                    _spec(
                        "browser_act",
                        "Batch up to ten steps using refs from the latest view or "
                        "browser_find. Use the site's own menus, search, filters and sort. "
                        "Call browser tools one at a time and read each result first. Send any "
                        "risky step on its own. Prefer a ref; use click_at (x, y) or drag_at "
                        "(x, y, to_x, to_y), in CSS pixels of the viewport as in a snapshot "
                        "[box=...], only for a widget with no usable element ref, a slider, or "
                        "a canvas.",
                        _Act,
                    ),
                    self.act,
                ),
                (
                    _spec(
                        "browser_check",
                        "Find the human check in front of the page, press it like a person, "
                        "and say what happened.",
                        _Check,
                    ),
                    self.check,
                ),
            )
        )

    async def navigate(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            url = _Navigate.model_validate(arguments).url
        except ValidationError:
            return ToolResult("Give browser_navigate a valid URL.", True)
        if not _validate_url(url):
            return ToolResult(
                "Only HTTP and HTTPS URLs without embedded credentials are allowed.", True
            )
        if is_engine_url(url, self._browser.engine_ports):
            # Hard deny before the gate: no policy choice or approval opens it.
            return ToolResult(_ENGINE_PAGE, True)
        async with self._browser.actions(run.run_id):
            view = self._browser.view(run.run_id)
            previous_epoch = view.epoch
        decision = await self._gate.check(run, "browser_navigate", ToolTarget(url, "navigate"))
        async with self._browser.actions(run.run_id):
            if view.epoch != previous_epoch:
                return _changed()
            try:
                if denied := decision.refusal("Max did not allow navigation."):
                    return ToolResult(denied, True)
                await self._browser.session()
                if denied := decision.refusal("Max did not allow navigation."):
                    return ToolResult(denied, True)
                return _result(await view.navigate(url))
            except PlaywrightError as error:
                reason = log_browser_failure("browser_navigate", error)
                return ToolResult(
                    f"The browser could not open this page: {reason}.{closed_hint(reason)}", True
                )

    async def look(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            _NoArguments.model_validate(arguments)
        except ValidationError:
            return ToolResult("browser_look takes no arguments.", True)
        return await self._gated_read(
            run, "browser_look", "Max did not allow this look.", lambda view: view.look()
        )

    async def find(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            text = _Find.model_validate(arguments).text
        except ValidationError:
            return ToolResult("Give browser_find the text to search for.", True)
        return await self._gated_read(
            run, "browser_find", "Max did not allow this search.", lambda view: view.find(text)
        )

    async def _gated_read(
        self,
        run: RunContext,
        tool: str,
        refusal: str,
        read: Callable[[BrowserView], Awaitable[str]],
    ) -> ToolResult:
        """Read the current page through the gate, the way browser_look always has."""
        async with self._browser.actions(run.run_id):
            view = self._browser.view(run.run_id)
            previous_epoch = view.epoch
            try:
                url = await view.current_url()
                served_locally = await view.served_locally()
            except BrowserDriverError:
                url = None  # The lazy browser has not started yet.
                served_locally = False
        if url is not None and is_engine_url(url, self._browser.engine_ports):
            return ToolResult(_ENGINE_PAGE, True)
        target = ToolTarget(url or "about:blank", "look", local_network=served_locally)
        decision = await self._gate.check(run, tool, target)
        async with self._browser.actions(run.run_id):
            if view.epoch != previous_epoch:
                return _changed()
            try:
                if denied := decision.refusal(refusal):
                    return ToolResult(denied, True)
                await self._browser.session()
                if url is not None and (
                    view.epoch != previous_epoch or await view.current_url() != url
                ):
                    return _changed()
                if denied := decision.refusal(refusal):
                    return ToolResult(denied, True)
                return _result(await read(view))
            except PlaywrightError as error:
                reason = log_browser_failure(tool, error)
                return ToolResult(
                    f"The browser could not read this page: {reason}.{closed_hint(reason)}", True
                )
            except BrowserDriverError as error:
                _LOG.warning("browser_tool_failed", extra={"tool": tool, "error": str(error)})
                return ToolResult(f"The browser could not read this page: {error}.", True)

    async def _plan(self, view: BrowserView, steps: list[Step]) -> _Plan | ToolResult:
        url = view.issued_url()
        if url == "about:blank":
            return ToolResult("Open or look at a page before using browser_act.", True)
        targets: list[ToolTarget] = []
        identities: list[ActionIdentity] = []
        for step in steps:
            ref = view.issued_ref(step.ref) if step.ref is not None else None
            if step.ref is not None and ref is None:
                return ToolResult(
                    "Look again and use an element from the latest browser view.", True
                )
            live = await view.plan(step, ref)
            if live.surface != url:
                return _changed()
            identities.append(live)
            targets.append(
                ToolTarget(
                    url,
                    step.action,
                    live.role,
                    live.name,
                    key=step.key,
                    text=step.text,
                    fields=live.fields,
                )
            )
        return _Plan(view.epoch, tuple(targets), tuple(identities))

    async def act(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            steps = _Act.model_validate(arguments).steps
        except ValidationError:
            return ToolResult("Give browser_act between one and ten valid steps.", True)
        view = self._browser.view(run.run_id)
        try:
            async with self._browser.actions(run.run_id):
                planned = await self._plan(view, steps)
            if isinstance(planned, ToolResult):
                return planned
            if risky_batch(self._gate, run, "browser_act", planned.targets):
                return ToolResult(RISKY_BATCH, True)
            decisions: list[GateDecision] = []
            for target in planned.targets:
                decision = await self._gate.check(run, "browser_act", target)
                if denied := decision.refusal("Max did not allow this action."):
                    return ToolResult(denied, True)
                decisions.append(decision)
            # A step the gate passed as a commit may have its own confirm()
            # accepted; every other dialog is dismissed.
            commits = [
                classify(classifier_target("browser_act", target)).risky
                for target in planned.targets
            ]
            async with self._browser.actions(run.run_id):
                if view.epoch != planned.epoch:
                    return _changed()
                return _result(
                    await view.act_checked(
                        steps, planned.identities, [item.live for item in decisions], commits
                    )
                )
        except BrowserDriverError as error:
            _LOG.warning("browser_tool_failed", extra={"tool": "browser_act", "error": error.code})
            return ToolResult("The browser could not complete these steps. Look again.", True)
        except PlaywrightError as error:
            log_browser_failure("browser_act", error)
            return ToolResult("The browser could not complete these steps. Look again.", True)

    async def _probe_check(self, view: BrowserView, url: str, epoch: int) -> Reading | ToolResult:
        """The checks on the page the model last saw, read under the actions
        lock; a page that moved on since then is reported as changed."""
        try:
            async with self._browser.actions(view.run_id):
                if view.epoch != epoch:
                    return _changed()
                await self._browser.session()
                if await view.current_url() != url:
                    return _changed()
                return await view.probe_checks()
        except BrowserDriverError as error:
            _LOG.warning(
                "browser_tool_failed", extra={"tool": "browser_check", "error": error.code}
            )
            return ToolResult("The browser could not read this page. Look again.", True)
        except PlaywrightError as error:
            log_browser_failure("browser_check", error)
            return ToolResult("The browser could not read this page. Look again.", True)

    async def check(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            timeout_s = _Check.model_validate(arguments).timeout_s
        except ValidationError:
            return ToolResult("Give browser_check a timeout in seconds.", True)
        view = self._browser.view(run.run_id)
        async with self._browser.actions(run.run_id):
            previous_epoch = view.epoch
            url = view.issued_url()
        if url == "about:blank":
            return ToolResult("Open or look at a page before using browser_check.", True)
        reading = await self._probe_check(view, url, previous_epoch)
        if isinstance(reading, ToolResult):
            return reading
        # The gate is consulted before any press, outside the actions lock so
        # waiting on the owner does not hold the browser. Without an approval
        # nothing is pressed; with one, ``live`` is re-checked before each press.
        front = front_check(reading.checks)
        authorized: tuple[str, str] | None = None
        live: Callable[[], bool] | None = None
        if front is not None and front.role in ("checkbox", "hold", "widget") and not front.passed:
            decision = await self._gate.check(
                run, "browser_check", ToolTarget(url, "browser_check", front.role, front.text)
            )
            if denied := decision.refusal("Max did not allow this check."):
                return ToolResult(denied, True)
            authorized = (front.kind, front.role)
            live = decision.live
        try:
            async with self._browser.actions(run.run_id):
                if view.epoch != previous_epoch or await view.current_url() != url:
                    return _changed()
                outcome = await view.check(timeout_s, authorized, live)
        except CheckRefusedError as error:
            return ToolResult(str(error), True)
        except BrowserDriverError as error:
            _LOG.warning(
                "browser_tool_failed", extra={"tool": "browser_check", "error": error.code}
            )
            return ToolResult("The browser could not finish this check. Look again.", True)
        except PlaywrightError as error:
            log_browser_failure("browser_check", error)
            return ToolResult("The browser could not finish this check. Look again.", True)
        if outcome.result == "unfinished":
            # The tab is left open for the owner: it outlives the run (bounded).
            self._browser.hold_for_owner(run.run_id)
        elif outcome.result == "passed":
            self._browser.release_hold(run.run_id)
        images = (outcome.crop,) if outcome.crop is not None else ()
        return ToolResult(render_check(outcome), False, images)
