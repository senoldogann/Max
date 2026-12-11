"""BrowserView: the thin adapter the tools layer wraps.

One view per run on the run's own page: the last view is kept as that run's
diff base, and three calls return what the model reads: ``navigate``,
``look`` (always the full budgeted view, resetting the diff base) and
``act`` (the per-step outcomes followed by the settled diff). A typed
driver error is one actionable line, never swallowed and never a stack of
Playwright text. The diff base never crosses runs (task 138).
"""

import secrets
from collections.abc import Callable, Sequence

from maxd.action_identity import ActionIdentity
from maxd.browser.driver import (
    BrowserDriverError,
    CheckOutcome,
    ChromeSession,
    ElementRef,
    Reading,
    Step,
    StepResult,
    parse_snapshot_refs,
)
from maxd.browser.snapshot import parse_snapshot
from maxd.browser.view.render import PreviousView, RenderedView, render_find, render_view

_HINTS: dict[str, str] = {
    "stale_ref": "look again and use a ref from the new view",
    "target_not_actionable": "look again; the target may have moved, hidden or changed",
    "navigation_timeout": "check the URL, or try navigating again",
    "browser_error": "look again to see the current page",
}


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _error_line(code: str, message: str) -> str:
    hint: str = _HINTS.get(code, _HINTS["browser_error"])
    return f"error [{code}]: {_one_line(message)}; {hint}"


def _outcome_line(result: StepResult) -> str:
    if result.ok:
        settled: str = "" if result.settled else " (page did not settle)"
        return f"step {result.index + 1} {result.action}: ok{settled}"
    code: str = result.error_code or "browser_error"
    return f"step {result.index + 1} {result.action}: " + _error_line(
        code, result.error or "the step failed"
    )


class BrowserView:
    """The model-facing browser: navigate, look, find, and act for a settled diff."""

    def __init__(self, session: ChromeSession, run_id: str) -> None:
        self._session = session
        self._run_id = run_id
        self._previous: PreviousView | None = None
        # The page a find read before any view existed: its refs are actable
        # against this URL, while the diff base stays unset.
        self._find_url: str | None = None
        self._visible_refs: dict[str, ElementRef] = {}
        self._epoch = 0
        self._generation = session.generation(run_id)

    @property
    def run_id(self) -> str:
        """The run this view belongs to."""
        return self._run_id

    @property
    def epoch(self) -> int:
        generation = self._session.generation(self._run_id)
        if generation != self._generation:
            self._generation = generation
            self._epoch += 1
            self._previous = None
            self._find_url = None
            self._visible_refs = {}
        return self._epoch

    def issued_url(self) -> str:
        """URL attached to the latest issued view, without reading the browser again."""
        _ = self.epoch
        if self._previous is not None:
            return self._previous.url
        return self._find_url or "about:blank"

    def issued_ref(self, ref: str) -> ElementRef | None:
        """The driver role and name for a ref present in that issued view."""
        _ = self.epoch
        return self._visible_refs.get(ref)

    async def current_url(self) -> str:
        return await self._session.current_url(self._run_id)

    async def plan(self, step: Step, expected: ElementRef | None) -> ActionIdentity:
        return await self._session.plan(self._run_id, step, expected)

    async def probe_checks(self) -> Reading:
        """The human checks in front of this run's page."""
        return await self._session.probe_checks(self._run_id)

    async def check(
        self,
        timeout_s: float,
        authorized: tuple[str, str] | None,
        live: Callable[[], bool] | None,
    ) -> CheckOutcome:
        """Press the human check in front of this run's page (see ChromeSession.check)."""
        return await self._session.check(self._run_id, timeout_s, authorized, live)

    def _remember(self, rendered: RenderedView) -> None:
        self._previous = rendered.previous
        self._find_url = None
        body = rendered.previous.body
        refs = {line.ref for line in parse_snapshot(body) if line.role and line.ref is not None}
        self._visible_refs = {
            ref: target for ref, target in parse_snapshot_refs(body).items() if ref in refs
        }

    async def navigate(self, url: str) -> str:
        """Go to ``url`` and return the full budgeted view of the page there."""
        self._epoch = self.epoch + 1
        self._previous = None
        self._find_url = None
        self._visible_refs = {}
        try:
            await self._session.navigate(self._run_id, url)
            return await self._full_view()
        except BrowserDriverError as error:
            return _error_line(error.code, str(error))

    async def look(self) -> str:
        """The full budgeted view of the current page; resets the diff base."""
        self._epoch = self.epoch + 1
        try:
            return await self._full_view()
        except BrowserDriverError as error:
            return _error_line(error.code, str(error))

    async def find(self, text: str) -> str:
        """Lines and links of the whole current page that contain ``text``.

        The refs it shows become actable, merged into the issued refs without
        touching the diff base; a ref from an earlier view stays as it was.
        """
        self._epoch = self.epoch + 1
        try:
            snapshot = await self._session.snapshot(self._run_id)
        except BrowserDriverError as error:
            return _error_line(error.code, str(error))
        found = render_find(snapshot, text, secrets.token_hex(8))
        if self._previous is None and self._find_url != snapshot.url:
            # Without a view the refs answer for the page the finds read; one
            # from another page would pass the gate under this page's URL.
            self._find_url = snapshot.url
            self._visible_refs = {}
        shown = set(found.refs)
        self._visible_refs.update(
            {
                ref: target
                for ref, target in parse_snapshot_refs(snapshot.text).items()
                if ref in shown
            }
        )
        return found.text

    async def act(self, steps: Sequence[Step]) -> str:
        return await self.act_checked(steps, None, None)

    async def act_checked(
        self,
        steps: Sequence[Step],
        approved: Sequence[ActionIdentity] | None,
        live: Sequence[Callable[[], bool] | None] | None,
    ) -> str:
        """Run gated steps, then return their outcomes and the settled diff."""
        self._epoch = self.epoch + 1
        try:
            result = await self._session.act_checked(self._run_id, steps, approved, live)
        except BrowserDriverError as error:
            return _error_line(error.code, str(error))
        except ValueError as error:
            return f"error [invalid_steps]: {_one_line(str(error))}"
        lines: list[str] = [_outcome_line(step) for step in result.results]
        if any(step.error_code == "approval_target_changed" for step in result.results):
            self._previous = None
            self._find_url = None
            self._visible_refs = {}
            return "\n".join(lines)
        try:
            snapshot = await self._session.snapshot(self._run_id)
        except BrowserDriverError as error:
            self._previous = None
            self._find_url = None
            self._visible_refs = {}
            lines.append(_error_line(error.code, str(error)))
            return "\n".join(lines)
        rendered: RenderedView = render_view(snapshot, self._previous, secrets.token_hex(8))
        self._remember(rendered)
        lines.append(rendered.text)
        return "\n".join(lines)

    async def _full_view(self) -> str:
        snapshot = await self._session.snapshot(self._run_id)
        rendered: RenderedView = render_view(snapshot, None, secrets.token_hex(8))
        self._remember(rendered)
        return rendered.text
