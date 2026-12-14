"""BrowserView: the thin adapter the tools layer wraps.

One view per run on the run's own page: the last view is kept as that run's
diff base, and three calls return what the model reads: ``navigate``,
``look`` (always the full budgeted view, resetting the diff base) and
``act`` (the per-step outcomes followed by the settled diff). A typed
driver error is one actionable line, never swallowed and never a stack of
Playwright text. The diff base never crosses runs (task 138). Each result
starts with what the run's tabs did on their own since the last one (a
dialog Max answered, a new tab), and a local-network page the gate never
saw is withheld (task 203).
"""

import secrets
from collections.abc import Callable, Sequence
from pathlib import Path

from playwright.async_api import ElementHandle, FileChooser, FilePayload

from maxd.action_identity import ActionIdentity
from maxd.browser.driver import (
    ApprovalTargetChangedError,
    BrowserDriverError,
    CheckOutcome,
    ChromeSession,
    DownloadStartedError,
    ElementRef,
    Reading,
    Step,
    StepResult,
    UploadRefusal,
    parse_snapshot_refs,
)
from maxd.browser.driver.inputs import InputFrame
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.driver.types import RawSnapshot, Screenshot
from maxd.browser.snapshot import fence_untrusted, parse_snapshot
from maxd.browser.view.notices import page_is_local, render_notices, withheld
from maxd.browser.view.readers import (
    render_answer,
    render_calls,
    render_console,
    render_records,
)
from maxd.browser.view.render import PreviousView, RenderedView, render_find, render_view
from maxd.browser.view.verify import page_state, render_verification, wants_check
from maxd.local_network import is_local_address, is_local_url

#: How long an act or navigation waits for the downloads it started to finish.
DOWNLOAD_WAIT_SECONDS = 60.0
#: How long a navigation that became a download waits for the download to show up.
_DOWNLOAD_START_SECONDS = 5.0
_DOWNLOADED = "The address started a download instead of opening a page; see the notice above."

_HINTS: dict[str, str] = {
    "stale_ref": "look again and use a ref from the new view",
    "secret_field": "ask the owner to type it themselves, or use a saved login",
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
        # Whether the gate judged the issued page as a local-network page.
        self._issued_local = False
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
            self._forget()
        return self._epoch

    def _forget(self) -> None:
        """Drop the diff base and every issued ref."""
        self._previous = None
        self._find_url = None
        self._visible_refs = {}
        self._issued_local = False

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

    async def served_locally(self) -> bool:
        """Whether the current page came from a local address (a public name may hide one)."""
        served = await self._session.served_from(self._run_id)
        return served is not None and is_local_address(served)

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

    def _remember(self, rendered: RenderedView, local: bool) -> None:
        self._previous = rendered.previous
        self._find_url = None
        self._issued_local = local
        body = rendered.previous.body
        refs = {line.ref for line in parse_snapshot(body) if line.role and line.ref is not None}
        self._visible_refs = {
            ref: target for ref, target in parse_snapshot_refs(body).items() if ref in refs
        }

    async def navigate(self, url: str) -> str:
        """Go to ``url`` and return the full budgeted view of the page there.

        An address that serves a download opens no page: the download is
        kept in the run's folder and its notice is the result.
        """
        self._epoch = self.epoch + 1
        self._forget()
        files = self._session.files
        before = files.started(self._run_id)
        try:
            await self._session.navigate(self._run_id, url)
            # The gate judged the address asked for, not where it led.
            return await self._full_view(is_local_url(url))
        except DownloadStartedError:
            await files.wait_started(self._run_id, before, _DOWNLOAD_START_SECONDS)
            await files.finish(self._run_id, DOWNLOAD_WAIT_SECONDS)
            return self._notes(url) + _DOWNLOADED
        except BrowserDriverError as error:
            return _error_line(error.code, str(error))

    async def screenshot(
        self, element: tuple[str, ElementRef] | None, approved: ApprovedRead
    ) -> Screenshot:
        """A PNG of the run's current tab, or of one element of its latest view (a ref and
        what the view issued for it), saved in the run's folder; it never opens a tab."""
        files = self._session.files
        if element is None:
            png = await self._session.approved_image(self._run_id, approved, files.screenshot)
        else:
            ref, issued = element
            png = await self._session.approved_image(
                self._run_id, approved, lambda page: files.element_screenshot(page, ref, issued)
            )
        return Screenshot(png, files.save_screenshot(self._run_id, png))

    def downloads_dir(self) -> Path:
        """Where this run's downloads land; it may not exist yet."""
        return self._session.files.downloads_dir(self._run_id)

    def chooser(self) -> FileChooser | None:
        """The file chooser a page of this run opened and nobody answered yet."""
        return self._session.files.chooser(self._run_id)

    async def input_frame(self, ref: str, issued: ElementRef) -> InputFrame:
        """The frame holding the input ``ref`` names (task 327)."""
        files = self._session.files
        return await self._session.on_page(
            self._run_id, lambda page: files.input_frame(page, ref, issued)
        )

    async def chooser_frame(self, chooser: FileChooser) -> InputFrame:
        """The frame holding the input that opened ``chooser`` (task 327)."""
        return await self._session.files.chooser_frame(chooser)

    async def upload(
        self, chooser: FileChooser, files: list[FilePayload], refusal: UploadRefusal
    ) -> None:
        """Answer ``chooser`` with ``files``, if it is still on the run's current tab.

        The files are buffers the tool read after the gate, never paths.
        """
        run_files = self._session.files
        await self._session.on_page(
            self._run_id, lambda page: run_files.answer(self._run_id, chooser, files, page, refusal)
        )

    async def handle_frame_url(self, handle: ElementHandle) -> str:
        """The URL of the frame holding the captured input handle now (task 327)."""
        return await self._session.files.handle_frame_url(handle)

    async def dispose_handle(self, handle: ElementHandle) -> None:
        """Release the captured input handle when the upload call ends."""
        await self._session.files.dispose_handle(handle)

    async def check_file_input(self, handle: ElementHandle, ref: str | None) -> bool:
        """Refuse unless the handle is a file input; return its ``multiple``."""
        return await self._session.files.check_file_input(handle, ref)

    async def fill_file_input(
        self, handle: ElementHandle, files: list[FilePayload], refusal: UploadRefusal
    ) -> None:
        """Give ``files`` to the captured file input handle; no chooser opens.

        The handle is the one capture took before the gate (task 327
        round 5); no ref is resolved again after it, and no session lock
        is taken between the recheck and the fill. The files are buffers
        the tool read after the gate, never paths.
        """
        await self._session.files.fill_file_input(handle, files, refusal)

    async def look(self) -> str:
        url = await self.current_url()
        return await self.look_approved(
            ApprovedRead(url, is_local_url(url) or await self.served_locally())
        )

    async def _approved_snapshot(self, approved: ApprovedRead) -> RawSnapshot:
        self._epoch = self.epoch + 1
        try:
            snapshot = await self._session.approved_snapshot(self._run_id, approved)
            approved.verify(snapshot.url, snapshot.served_from)
            return snapshot
        except ApprovalTargetChangedError:
            self._forget()
            raise

    async def look_approved(self, approved: ApprovedRead) -> str:
        snapshot = await self._approved_snapshot(approved)
        return self._render(snapshot, None, approved.local)

    async def find(self, text: str, approved: ApprovedRead) -> str:
        """Merge matching refs without changing the diff base."""
        snapshot = await self._approved_snapshot(approved)
        notes = self._notes(snapshot.url)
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
        if self._previous is None:
            self._issued_local = page_is_local(snapshot)
        return notes + found.text

    async def console(self, level: str | None, limit: int) -> str:
        """The run's tab's console lines of ``level`` (all when none), newest first.

        Read from what the tab's events already kept: no round trip to the page.
        """
        self._epoch = self.epoch + 1
        try:
            url = await self.current_url()
        except BrowserDriverError as error:
            return _error_line(error.code, str(error))
        return render_console(
            url, self._session.console(self._run_id), level, limit, secrets.token_hex(8)
        )

    async def network(self, needle: str, limit: int) -> str:
        """The XHR and fetch calls the run's tab made, newest first, ``needle`` at most."""
        self._epoch = self.epoch + 1
        try:
            url = await self.current_url()
        except BrowserDriverError as error:
            return _error_line(error.code, str(error))
        return render_calls(
            url, self._session.calls(self._run_id), needle, limit, secrets.token_hex(8)
        )

    async def network_answer(self, number: int) -> str:
        """What one kept call's server answered, with the values that name a secret hidden."""
        self._epoch = self.epoch + 1
        try:
            url = await self.current_url()
            answer = await self._session.answer(self._run_id, number)
        except BrowserDriverError as error:
            return _error_line(error.code, str(error))
        return render_answer(url, number, answer, secrets.token_hex(8))

    async def extract(
        self, records: str, fields: dict[str, str], limit: int, approved: ApprovedRead
    ) -> str:
        """Records read by a CSS field spec; a field that takes a secret is never read."""
        self._epoch = self.epoch + 1
        try:
            url = await self.current_url()
            found = await self._session.extract(self._run_id, records, fields, limit, approved)
        except BrowserDriverError as error:
            return _error_line(error.code, str(error))
        return render_records(url, found, secrets.token_hex(8))

    async def act(self, steps: Sequence[Step]) -> str:
        return await self.act_checked(steps, None, None, None)

    async def act_checked(
        self,
        steps: Sequence[Step],
        approved: Sequence[ActionIdentity] | None,
        live: Sequence[Callable[[], bool] | None] | None,
        commits: Sequence[bool] | None,
    ) -> str:
        """Run gated steps, then return their outcomes and the settled diff.

        A step that opened a new tab moves the run there: the view is then
        the new tab's full view, after a notice that names it.
        """
        self._epoch = self.epoch + 1
        started_local = self._issued_local
        before = self._previous
        try:
            result = await self._session.act_checked(self._run_id, steps, approved, live, commits)
        except BrowserDriverError as error:
            return _error_line(error.code, str(error))
        except ValueError as error:
            return f"error [invalid_steps]: {_one_line(str(error))}"
        # A download a step started is kept before the view, so its notice leads it.
        await self._session.files.finish(self._run_id, DOWNLOAD_WAIT_SECONDS)
        lines: list[str] = [_outcome_line(step) for step in result.results]
        if any(step.error_code == "approval_target_changed" for step in result.results):
            self._forget()
            return "\n".join(lines)
        try:
            snapshot = await self._session.snapshot(self._run_id)
        except BrowserDriverError as error:
            self._forget()
            lines.append(_error_line(error.code, str(error)))
            return "\n".join(lines)
        # A new tab is a new generation: reading the epoch drops the diff
        # base, so the new tab's view is full, not a diff.
        _ = self.epoch
        view = self._render(snapshot, self._previous, started_local)
        after = self._previous
        if after is not None and wants_check([step.action for step in steps]):
            lines.append(self._step_check(before, after))
        lines.append(view)
        return "\n".join(lines)

    @staticmethod
    def _step_check(before: PreviousView | None, after: PreviousView) -> str:
        """What the steps changed, fenced as page text (see ``maxd.browser.view.verify``)."""
        earlier = None if before is None else page_state(before.url, before.body)
        check = render_verification(earlier, page_state(after.url, after.body))
        return fence_untrusted(after.url, check, secrets.token_hex(8))

    async def _full_view(self, gate_saw_local: bool) -> str:
        snapshot = await self._session.snapshot(self._run_id)
        return self._render(snapshot, None, gate_saw_local)

    def _render(
        self, snapshot: RawSnapshot, previous: PreviousView | None, gate_saw_local: bool
    ) -> str:
        """The notices, then the view, unless the page is withheld."""
        nonce = secrets.token_hex(8)
        notes = render_notices(snapshot.url, self._session.notices(self._run_id), nonce)
        if refused := withheld(snapshot, gate_saw_local, self._session.engine_ports):
            self._forget()
            return notes + refused + "\n" + fence_untrusted(snapshot.url, "# not read", nonce)
        rendered: RenderedView = render_view(snapshot, previous, nonce)
        self._remember(rendered, page_is_local(snapshot))
        return notes + rendered.text

    def _notes(self, url: str) -> str:
        return render_notices(url, self._session.notices(self._run_id), secrets.token_hex(8))
