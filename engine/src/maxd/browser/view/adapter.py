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
    parse_snapshot_refs,
)
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.driver.types import RawSnapshot
from maxd.browser.replay_locator import Locator, locator_index, locator_key
from maxd.browser.snapshot import SnapshotLine, fence_untrusted, parse_snapshot
from maxd.browser.view.errors import error_line, one_line
from maxd.browser.view.navigation import NavigationView, ViewToken
from maxd.browser.view.notices import page_is_local, render_notices, withheld
from maxd.browser.view.readers import (
    render_answer,
    render_calls,
    render_console,
    render_records,
)
from maxd.browser.view.render import (
    PreviousView,
    RenderedView,
    redacted_snapshot,
    render_find,
    render_redacted,
)
from maxd.browser.view.uploads import UploadsView
from maxd.browser.view.verify import redacted_states, render_verification, wants_check
from maxd.local_network import is_local_url, served_locally

#: How long an act or navigation waits for the downloads it started to finish.
DOWNLOAD_WAIT_SECONDS = 60.0
#: How long a navigation that became a download waits for the download to show up.
_DOWNLOAD_START_SECONDS = 5.0
_DOWNLOADED = "The address started a download instead of opening a page; see the notice above."


def _outcome_line(result: StepResult) -> str:
    if result.ok:
        settled: str = "" if result.settled else " (page did not settle)"
        return f"step {result.index + 1} {result.action}: ok{settled}"
    code: str = result.error_code or "browser_error"
    return f"step {result.index + 1} {result.action}: " + error_line(
        code, result.error or "the step failed"
    )


class BrowserView(UploadsView, NavigationView):
    """The model-facing browser: navigate, look, find, and act for a settled diff."""

    def __init__(self, session: ChromeSession, run_id: str, redact: Callable[[str], str]) -> None:
        self._session = session
        self._run_id = run_id
        self._redact = redact  # before any clip (task 639); the registry redacts again
        self._previous: PreviousView | None = None
        # The page a find read before any view existed: its refs are actable
        # against this URL, while the diff base stays unset.
        self._find_url: str | None = None
        self._visible_refs: dict[str, ElementRef] = {}
        # The latest raw snapshot's lines and viewport, for the ref marks a
        # whole-tab screenshot carries (task 559); dropped with the refs.
        self._mark_lines: tuple[SnapshotLine, ...] = ()
        self._mark_viewport: tuple[int, int] = (0, 0)
        self._mark_url = ""
        # Whether the gate judged the issued page as a local-network page.
        self._issued_local = False
        # Bumped where a new view is issued or an act starts.
        self._seq = 0
        # The token the issued refs and diff base belong to.
        self._refs_token: ViewToken | None = None
        self.track_replay = False
        self.replay_completed_act = False
        self._replay_refs: dict[str, Locator] = {}

    @property
    def run_id(self) -> str:
        """The run this view belongs to."""
        return self._run_id

    def token(self) -> ViewToken:
        """The view's validity now, read without side effects."""
        return ViewToken(self._session.generation(self._run_id), self._seq)

    def changed_since(self, token: ViewToken) -> bool:
        """Whether the page or issued view moved on since ``token``;
        refs from an older generation are forgotten here."""
        self._sync_refs()
        return self.token() != token

    def _bump(self) -> None:
        """A new view is being issued, or an act is starting."""
        self._seq += 1

    def _sync_refs(self) -> None:
        """Forget issued refs the page generation has left behind."""
        refs = self._refs_token
        if refs is not None and refs.generation != self._session.generation(self._run_id):
            self._forget()

    def _forget(self) -> None:
        """Drop the diff base and every issued ref."""
        self._previous = None
        self._find_url = None
        self._visible_refs = {}
        self._mark_lines = ()
        self._mark_viewport = (0, 0)
        self._mark_url = ""
        self._replay_refs = {}
        self._issued_local = False
        self._refs_token = None

    def issued_url(self) -> str:
        """URL attached to the latest issued view, without reading the browser again."""
        self._sync_refs()
        if self._previous is not None:
            return self._previous.url
        return self._find_url or "about:blank"

    def issued_ref(self, ref: str) -> ElementRef | None:
        """The driver role and name for a ref present in that issued view."""
        self._sync_refs()
        return self._visible_refs.get(ref)

    def replay_refs(self) -> dict[str, Locator]:
        """Only unique targets also exposed by the ordinary issued view."""
        self._sync_refs()
        return {
            ref: target for ref, target in self._replay_refs.items() if ref in self._visible_refs
        }

    async def replay_matches(self, url: str, targets: dict[str, str]) -> bool:
        snapshot = await self._session.snapshot(self._run_id)
        if snapshot.url != url or withheld(
            snapshot, self._issued_local, self._session.engine_ports
        ):
            return False
        current = locator_index(snapshot.text)
        return all(
            (seen := current.get(ref)) is not None and locator_key(seen) == target
            for ref, target in targets.items()
        )

    async def current_url(self) -> str:
        return await self._session.current_url(self._run_id)

    async def served_locally(self, url: str) -> bool:
        """Whether the current page, at ``url``, is local by its address or its server's
        (a public name may hide a local one); an unknown web server counts as local."""
        return served_locally(url, await self._session.served_from(self._run_id))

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

    def _remember_marks(self, snapshot: RawSnapshot) -> None:
        self._mark_lines = parse_snapshot(snapshot.text)
        self._mark_viewport = (snapshot.viewport_width, snapshot.viewport_height)
        self._mark_url = snapshot.url

    def _remember(self, rendered: RenderedView, local: bool, token: ViewToken) -> None:
        self._previous = rendered.previous
        self._find_url = None
        self._issued_local = local
        body = rendered.previous.body
        refs = {line.ref for line in parse_snapshot(body) if line.role and line.ref is not None}
        self._visible_refs = {
            ref: target for ref, target in parse_snapshot_refs(body).items() if ref in refs
        }
        self._refs_token = token

    async def navigate(self, url: str) -> str:
        """Go to ``url`` and return the full budgeted view of the page there.

        An address that serves a download opens no page: the download is
        kept in the run's folder and its notice is the result.
        """
        self._bump()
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
            return error_line(error.code, str(error))

    async def look(self) -> str:
        url = await self.current_url()
        return await self.look_approved(ApprovedRead(url, await self.served_locally(url)))

    async def _approved_snapshot(
        self, approved: ApprovedRead, links: bool = False
    ) -> tuple[RawSnapshot, ViewToken]:
        self._sync_refs()
        self._bump()
        token = self.token()
        try:
            snapshot = await self._session.approved_snapshot(self._run_id, approved, links)
            approved.verify(snapshot.url, snapshot.served_from)
            return snapshot, token
        except ApprovalTargetChangedError:
            self._forget()
            raise

    async def look_approved(self, approved: ApprovedRead) -> str:
        snapshot, token = await self._approved_snapshot(approved)
        return self._render(snapshot, None, approved.local, token)

    async def find(self, text: str, approved: ApprovedRead) -> str:
        """Merge matching refs without changing the diff base."""
        snapshot, token = await self._approved_snapshot(approved)
        notes = self._notes(snapshot.url)
        redacted = redacted_snapshot(snapshot, self._redact)
        found = render_find(redacted, text, secrets.token_hex(8), self._redact)
        self._issue_found(snapshot, found.refs, token)
        return notes + found.text

    def _issue_found(self, snapshot: RawSnapshot, refs: Sequence[str], token: ViewToken) -> None:
        """Make the refs a find or a link list showed actable, keeping the diff base."""
        self._remember_marks(snapshot)
        self._replay_refs = locator_index(snapshot.text) if self.track_replay else {}
        if self._previous is None and self._find_url != snapshot.url:
            # Without a view the refs answer for the page the finds read; one
            # from another page would pass the gate under this page's URL.
            self._find_url = snapshot.url
            self._visible_refs = {}
        shown = set(refs)
        self._visible_refs.update(
            {
                ref: target
                for ref, target in parse_snapshot_refs(snapshot.text).items()
                if ref in shown
            }
        )
        if self._previous is None:
            self._issued_local = page_is_local(snapshot)
        self._refs_token = token

    async def console(self, level: str | None, limit: int) -> str:
        """The run's tab's console lines of ``level`` (all when none), newest first.

        Read from what the tab's events already kept: no round trip to the page.
        """
        self._sync_refs()
        self._bump()
        try:
            url = await self.current_url()
        except BrowserDriverError as error:
            return error_line(error.code, str(error))
        entries = self._session.console(self._run_id)
        return render_console(url, entries, level, limit, secrets.token_hex(8), self._redact)

    async def network(self, needle: str, limit: int) -> str:
        """The XHR and fetch calls the run's tab made, newest first, ``needle`` at most."""
        self._sync_refs()
        self._bump()
        try:
            url = await self.current_url()
        except BrowserDriverError as error:
            return error_line(error.code, str(error))
        calls = self._session.calls(self._run_id)
        return render_calls(url, calls, needle, limit, secrets.token_hex(8), self._redact)

    async def network_answer(self, number: int) -> str:
        """What one kept call's server answered, with the values that name a secret hidden."""
        self._sync_refs()
        self._bump()
        try:
            url = await self.current_url()
            answer = await self._session.answer(self._run_id, number, self._redact)
        except BrowserDriverError as error:
            return error_line(error.code, str(error))
        return render_answer(url, number, answer, secrets.token_hex(8))

    async def extract(
        self, records: str, fields: dict[str, str], limit: int, approved: ApprovedRead
    ) -> str:
        """Records read by a CSS field spec; a field that takes a secret is never read."""
        self._sync_refs()
        self._bump()
        try:
            url = await self.current_url()
            found = await self._session.extract(self._run_id, records, fields, limit, approved)
        except BrowserDriverError as error:
            return error_line(error.code, str(error))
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
        self.replay_completed_act = False
        self._sync_refs()
        self._bump()
        started_local = self._issued_local
        before = self._previous
        try:
            result = await self._session.act_checked(self._run_id, steps, approved, live, commits)
        except BrowserDriverError as error:
            return error_line(error.code, str(error))
        except ValueError as error:
            return f"error [invalid_steps]: {one_line(str(error))}"
        # A download a step started is kept before the view, so its notice leads it.
        await self._session.files.finish(self._run_id, DOWNLOAD_WAIT_SECONDS)
        lines: list[str] = [_outcome_line(step) for step in result.results]
        if any(step.error_code == "approval_target_changed" for step in result.results):
            self._forget()
            return "\n".join(lines)
        token = self.token()
        try:
            snapshot = await self._session.snapshot(self._run_id)
        except BrowserDriverError as error:
            self._forget()
            lines.append(error_line(error.code, str(error)))
            return "\n".join(lines)
        # A new tab is a new generation: syncing drops the diff
        # base, so the new tab's view is full, not a diff.
        self._sync_refs()
        view = self._render(snapshot, self._previous, started_local, token)
        self.replay_completed_act = (
            self._previous is not None
            and len(result.results) == len(steps)
            and all(step.ok and step.settled for step in result.results)
        )
        after = self._previous
        if after is not None and wants_check([step.action for step in steps]):
            lines.append(self._step_check(before, after))
        lines.append(view)
        return "\n".join(lines)

    def _step_check(self, before: PreviousView | None, after: PreviousView) -> str:
        """What the steps changed, fenced as page text (see ``maxd.browser.view.verify``)."""
        check = render_verification(*redacted_states(before, after, self._redact))
        return fence_untrusted(after.url, check, secrets.token_hex(8))

    async def _full_view(self, gate_saw_local: bool) -> str:
        token = self.token()
        snapshot = await self._session.snapshot(self._run_id)
        return self._render(snapshot, None, gate_saw_local, token)

    def _render(
        self,
        snapshot: RawSnapshot,
        previous: PreviousView | None,
        gate_saw_local: bool,
        token: ViewToken,
    ) -> str:
        """The notices, then the view, unless the page is withheld."""
        nonce = secrets.token_hex(8)
        notes = render_notices(
            snapshot.url, self._session.notices(self._run_id), nonce, self._redact
        )
        if refused := withheld(snapshot, gate_saw_local, self._session.engine_ports):
            self._forget()
            return notes + refused + "\n" + fence_untrusted(snapshot.url, "# not read", nonce)
        rendered = render_redacted(snapshot, previous, nonce, self._redact)
        self._remember(rendered, page_is_local(snapshot), token)
        self._remember_marks(snapshot)
        self._replay_refs = locator_index(snapshot.text) if self.track_replay else {}
        return notes + rendered.text

    def _notes(self, url: str) -> str:
        notices = self._session.notices(self._run_id)
        return render_notices(url, notices, secrets.token_hex(8), self._redact)
