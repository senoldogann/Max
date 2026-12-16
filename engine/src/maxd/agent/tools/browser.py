"""Browser tools, each on the calling run's own tab, with a gate before actions."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import cast
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.action_identity import ActionIdentity
from maxd.agent.gate.classifier import classify
from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser_read import ENGINE_PAGE, changed, gated_read
from maxd.agent.tools.gate import Gate, GateDecision, ToolTarget, refused_result_off_loop
from maxd.agent.tools.registry import JsonObject, ToolImage, ToolRegistry, ToolResult, ToolSpec
from maxd.agent.tools.replay_capture import capture, keep_capture, replayable
from maxd.agent.tools.replay_guard import REPLAY_BATCH
from maxd.agent.tools.targets import RISKY_BATCH, classifier_target, risky_batch
from maxd.browser.driver import (
    BrowserDriverError,
    CheckRefusedError,
    Reading,
    Step,
    front_check,
    render_check,
)
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.failures import closed_hint, failure_code, log_browser_failure
from maxd.browser.replay_recipe import ReplayBatch
from maxd.browser.replay_trail import ReplayTrail
from maxd.browser.service import BrowserService
from maxd.browser.snapshot import VIEW_BUDGET_CHARS
from maxd.browser.view import BrowserView, ViewToken
from maxd.desktop.escape_stop import bind_input
from maxd.local_network import is_engine_url

_LOG = logging.getLogger(__name__)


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


def browser_spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def valid_page_url(url: str) -> bool:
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


def text_result(text: str) -> ToolResult:
    initial = text.split("\n<", 1)[0]
    return ToolResult(text, text.startswith("error [") or ": error [" in initial)


@dataclass(frozen=True, slots=True)
class _Plan:
    token: ViewToken
    targets: tuple[ToolTarget, ...]
    identities: tuple[ActionIdentity, ...]


def _text_read(
    read: Callable[[BrowserView, ApprovedRead], Awaitable[str]],
) -> Callable[[BrowserView, ApprovedRead], Awaitable[ToolResult]]:
    async def result(view: BrowserView, approved: ApprovedRead) -> ToolResult:
        return text_result(await read(view, approved))

    return result


class BrowserTools:
    def __init__(
        self, browser: BrowserService, gate: Gate, trail: ReplayTrail | None = None
    ) -> None:
        self._browser = browser
        self._gate = gate
        self._trail = trail

    def _view(self, run: RunContext) -> BrowserView:
        view = self._browser.view(run.run_id, run.activity.redact)
        view.track_replay = self._trail is not None
        return view

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    browser_spec(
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
                    browser_spec(
                        "browser_look",
                        f"Read the current page in the run's tab ({VIEW_BUDGET_CHARS:,} "
                        "characters; '# truncated' means scroll with browser_act, whose result "
                        "shows the newly visible part). Use browser_find to search the whole "
                        "page for text, a control, or a link.",
                        _NoArguments,
                    ),
                    self.look,
                ),
                (
                    browser_spec(
                        "browser_find",
                        "Search the whole current page for text: matching lines with their "
                        "refs and matching links with absolute URLs, up to 30 each. Use it "
                        "when the view is truncated or the control you need is not in it.",
                        _Find,
                    ),
                    self.find,
                ),
                (
                    browser_spec(
                        "browser_act",
                        "Batch up to ten steps using refs from the latest view or "
                        "browser_find: put every step those refs already allow (type, type, "
                        "click) in one call, not one call per step. The result ends with the "
                        "new view. Use the site's own menus, search, filters and sort. Make "
                        "one browser call at a time, never in parallel, and read its result "
                        "before the next. Send any risky step on its own. Prefer a ref; use "
                        "click_at (x, y) or drag_at "
                        "(x, y, to_x, to_y), in CSS pixels of the viewport as in a snapshot "
                        "[box=...], only for a widget with no usable element ref, a slider, or "
                        "a canvas.",
                        _Act,
                    ),
                    self.act,
                ),
                (
                    browser_spec(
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
        if not valid_page_url(url):
            return ToolResult(
                "Only HTTP and HTTPS URLs without embedded credentials are allowed.", True
            )
        if is_engine_url(url, self._browser.engine_ports):
            # Hard deny before the gate: no policy choice or approval opens it.
            return ToolResult(ENGINE_PAGE, True)
        async with self._browser.actions(run.run_id):
            view = self._view(run)
            previous = view.token()
        decision = await self._gate.check(run, "browser_navigate", ToolTarget(url, "navigate"))
        async with self._browser.actions(run.run_id):
            if view.changed_since(previous):
                return changed()
            try:
                if denied := await refused_result_off_loop(
                    decision, "Max did not allow navigation."
                ):
                    return denied
                await self._browser.session()
                if denied := await refused_result_off_loop(
                    decision, "Max did not allow navigation."
                ):
                    return denied
                return text_result(await view.navigate(url))
            except PlaywrightError as error:
                reason = log_browser_failure("browser_navigate", error)
                return ToolResult(
                    f"The browser could not open this page: {reason}.{closed_hint(reason)}",
                    True,
                    error_code=failure_code(error),
                )
            except BrowserDriverError as error:
                _LOG.warning(
                    "browser_tool_failed", extra={"tool": "browser_navigate", "error": str(error)}
                )
                return ToolResult(
                    f"The browser could not open this page: {error}.",
                    True,
                    error_code=failure_code(error),
                )

    async def look(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            _NoArguments.model_validate(arguments)
        except ValidationError:
            return ToolResult("browser_look takes no arguments.", True)
        self._view(run)
        return await gated_read(
            self._browser,
            self._gate,
            run,
            "browser_look",
            "Max did not allow this look.",
            _text_read(lambda view, approved: view.look_approved(approved)),
        )

    async def find(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            text = _Find.model_validate(arguments).text
        except ValidationError:
            return ToolResult("Give browser_find the text to search for.", True)
        self._view(run)
        return await gated_read(
            self._browser,
            self._gate,
            run,
            "browser_find",
            "Max did not allow this search.",
            _text_read(lambda view, approved: view.find(text, approved)),
        )

    async def _plan(self, view: BrowserView, steps: list[Step]) -> _Plan | ToolResult:
        # Recorded before the planning awaits: a page change
        # during them is reported, not absorbed into the plan.
        token = view.token()
        url = view.issued_url()
        if url == "about:blank":
            return ToolResult("Open or look at a page before using browser_act.", True)
        targets: list[ToolTarget] = []
        identities: list[ActionIdentity] = []
        local_network = await view.served_locally(url)
        for step in steps:
            ref = view.issued_ref(step.ref) if step.ref is not None else None
            if step.ref is not None and ref is None:
                return ToolResult(
                    "Look again and use an element from the latest browser view.",
                    True,
                    error_code="not_found",
                )
            live = await view.plan(step, ref)
            if live.surface != url:
                return changed()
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
                    # A public name served from a local address is a LAN
                    # panel (task 246): the gate must see it, so a site
                    # rule is never offered for or matched on it.
                    local_network=local_network,
                )
            )
        if view.changed_since(token):
            return changed()
        return _Plan(token, tuple(targets), tuple(identities))

    @staticmethod
    async def _still_replay(view: BrowserView, batch: ReplayBatch, steps: list[Step]) -> bool:
        refs = {
            step.ref: trusted.target
            for step, trusted in zip(steps, batch.steps, strict=True)
            if step.ref is not None and step.action == trusted.action
        }
        return len(refs) == len(steps) and await view.replay_matches(batch.before.url, refs)

    async def act(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            steps = _Act.model_validate(arguments).steps
        except ValidationError:
            return ToolResult("Give browser_act between one and ten valid steps.", True)
        view = self._view(run)
        decisions: list[GateDecision] = []
        replay = REPLAY_BATCH.get()
        if replay is not None and len(steps) != len(replay.steps):
            return changed()
        try:
            async with self._browser.actions(run.run_id):
                if replay is not None and not await self._still_replay(view, replay, steps):
                    return changed()
                planned = await self._plan(view, steps)
                if isinstance(planned, ToolResult):
                    return planned
                recorded = (
                    capture(run, view, steps, planned.targets) if self._trail is not None else None
                )
                if replay is not None and not all(replayable(target) for target in planned.targets):
                    return ToolResult("This action cannot be replayed.", True)
            if await asyncio.to_thread(
                risky_batch, self._gate, run, "browser_act", planned.targets
            ):
                return ToolResult(RISKY_BATCH, True)
            for target in planned.targets:
                decision = await self._gate.check(run, "browser_act", target)
                if denied := await refused_result_off_loop(
                    decision, "Max did not allow this action."
                ):
                    return denied
                decisions.append(decision)
            # A step the gate passed as a commit may have its own confirm()
            # accepted; every other dialog is dismissed.
            commits = [
                classify(classifier_target("browser_act", target)).risky
                for target in planned.targets
            ]
            async with self._browser.actions(run.run_id):
                if view.changed_since(planned.token):
                    return changed()
                if replay is not None and not await self._still_replay(view, replay, steps):
                    return changed()
                with bind_input(self._browser.escape_stop, run.run_id):
                    result = text_result(
                        await view.act_checked(
                            steps, planned.identities, [item.live for item in decisions], commits
                        )
                    )
                if self._trail is not None and replay is None:
                    keep_capture(self._trail, run, view, recorded)
                return result
        except BrowserDriverError as error:
            _LOG.warning("browser_tool_failed", extra={"tool": "browser_act", "error": error.code})
            return ToolResult(
                "The browser could not complete these steps. Look again.",
                True,
                refusal=next(
                    (
                        refusal
                        for decision in decisions
                        if (refusal := decision.dispatch_refusal()) is not None
                    ),
                    None,
                ),
                error_code=failure_code(error),
            )
        except PlaywrightError as error:
            log_browser_failure("browser_act", error)
            return ToolResult(
                "The browser could not complete these steps. Look again.",
                True,
                error_code=failure_code(error),
            )

    async def _probe_check(
        self, view: BrowserView, url: str, token: ViewToken
    ) -> Reading | ToolResult:
        """The checks on the page the model last saw, read under the actions
        lock; a page that moved on since then is reported as changed."""
        try:
            async with self._browser.actions(view.run_id):
                if view.changed_since(token):
                    return changed()
                await self._browser.session()
                if await view.current_url() != url:
                    return changed()
                return await view.probe_checks()
        except BrowserDriverError as error:
            _LOG.warning(
                "browser_tool_failed", extra={"tool": "browser_check", "error": error.code}
            )
            return ToolResult(
                "The browser could not read this page. Look again.",
                True,
                error_code=failure_code(error),
            )
        except PlaywrightError as error:
            log_browser_failure("browser_check", error)
            return ToolResult(
                "The browser could not read this page. Look again.",
                True,
                error_code=failure_code(error),
            )

    async def check(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            timeout_s = _Check.model_validate(arguments).timeout_s
        except ValidationError:
            return ToolResult("Give browser_check a timeout in seconds.", True)
        view = self._view(run)
        async with self._browser.actions(run.run_id):
            previous = view.token()
            url = view.issued_url()
        if url == "about:blank":
            return ToolResult("Open or look at a page before using browser_check.", True)
        reading = await self._probe_check(view, url, previous)
        if isinstance(reading, ToolResult):
            return reading
        # The gate is consulted before any press, outside the actions lock so
        # waiting on the owner does not hold the browser. Without an approval
        # nothing is pressed; with one, ``live`` is re-checked before each press.
        front = front_check(reading.checks)
        authorized: tuple[str, str] | None = None
        live: Callable[[], bool] | None = None
        decision: GateDecision | None = None
        if front is not None and front.role in ("checkbox", "hold", "widget") and not front.passed:
            decision = await self._gate.check(
                run, "browser_check", ToolTarget(url, "browser_check", front.role, front.text)
            )
            if denied := await refused_result_off_loop(decision, "Max did not allow this check."):
                return denied
            authorized = (front.kind, front.role)
            live = decision.live
        try:
            async with self._browser.actions(run.run_id):
                if view.changed_since(previous) or await view.current_url() != url:
                    return changed()
                outcome = await view.check(timeout_s, authorized, live)
        except CheckRefusedError as error:
            return ToolResult(
                str(error),
                True,
                refusal=decision.dispatch_refusal() if decision is not None else None,
            )
        except BrowserDriverError as error:
            _LOG.warning(
                "browser_tool_failed", extra={"tool": "browser_check", "error": error.code}
            )
            return ToolResult(
                "The browser could not finish this check. Look again.",
                True,
                error_code=failure_code(error),
            )
        except PlaywrightError as error:
            log_browser_failure("browser_check", error)
            return ToolResult(
                "The browser could not finish this check. Look again.",
                True,
                error_code=failure_code(error),
            )
        if outcome.result == "unfinished":
            # The tab is left open for the owner: it outlives the run (bounded).
            self._browser.hold_for_owner(run.run_id)
        elif outcome.result == "passed":
            self._browser.release_hold(run.run_id)
        # The crop is an unmasked picture of the page: on a host where
        # this run filled a secret it is dropped, like a screenshot
        # there (security review of #516).
        refusal = run.activity.screenshot_refusal(url)
        crop = None if refusal else outcome.crop
        images = (ToolImage(crop, "image/jpeg"),) if crop is not None else ()
        text = render_check(outcome)
        if refusal and outcome.crop is not None:
            text = f"{text} {refusal}"
        return ToolResult(text, False, images)
