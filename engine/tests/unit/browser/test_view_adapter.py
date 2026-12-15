"""Unit tests: BrowserView state around a find before any look."""

import asyncio
from collections.abc import Callable, Sequence
from typing import cast

from maxd.action_identity import TARGET_CHANGED, ActionIdentity
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.browser.driver import ActResult, ChromeSession, ElementRef, RawSnapshot, Step, StepResult
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView
from support.gates import FullAutoGate

_SHOP = """\
- main [ref=e1] [box=0,0,1280,800]:
  - button "Go" [ref=e2] [box=10,100,80,32]
"""
_BANK = """\
- main [ref=e1] [box=0,0,1280,800]:
  - button "Pay" [ref=e3] [box=10,100,80,32]
"""
_SHOP_URL = "https://shop.example/"
_BANK_URL = "https://bank.example/"


class _NoDownloads:
    """The run's files when no step started a download."""

    async def finish(self, run_id: str, timeout_s: float) -> None:
        return None


class _FakeSession:
    """Each run's own page, as the per-run ChromeSession keeps them."""

    def __init__(self, pages: dict[str, tuple[str, str]]) -> None:
        self.pages = pages
        self.engine_ports = frozenset({8770})
        self.files = _NoDownloads()
        self.generations: dict[str, int] = {}
        self.bump_in_plan = False
        self.acted = False

    def generation(self, run_id: str) -> int:
        return self.generations.get(run_id, 0)

    async def plan(self, run_id: str, step: Step, expected: ElementRef | None) -> ActionIdentity:
        if self.bump_in_plan:
            # The page changed under the plan, as a fall-back would.
            self.generations[run_id] = self.generation(run_id) + 1
        return ActionIdentity(self.pages[run_id][0], "button", "Go", ())

    def notices(self, run_id: str) -> tuple[str, ...]:
        return ()

    async def served_from(self, run_id: str) -> str | None:
        # A public server, as a real page reports one.
        return "93.184.216.34"

    async def approved_snapshot(
        self, run_id: str, approved: ApprovedRead, links: bool = False
    ) -> RawSnapshot:
        return await self.snapshot(run_id)

    async def snapshot(self, run_id: str) -> RawSnapshot:
        url, text = self.pages[run_id]
        return RawSnapshot(
            text=text,
            url=url,
            title="",
            viewport_width=1280,
            viewport_height=800,
            scroll_x=0,
            scroll_y=0,
            secret_refs=frozenset(),
            # A public server, as a real page reports one.
            served_from="93.184.216.34",
        )

    async def act_checked(
        self,
        run_id: str,
        steps: Sequence[Step],
        approved: Sequence[ActionIdentity] | None,
        live: Sequence[Callable[[], bool] | None] | None,
        commits: Sequence[bool] | None,
    ) -> ActResult:
        self.acted = True
        return ActResult(
            results=tuple(
                StepResult(index, step.action, True, True, 0, 0, None, None)
                for index, step in enumerate(steps)
            ),
            settled=True,
        )


def test_find_before_any_look_makes_its_refs_actable_on_its_run_only() -> None:
    async def run() -> None:
        session = _FakeSession({"run-a": (_SHOP_URL, _SHOP), "run-b": (_BANK_URL, _BANK)})
        view_a = BrowserView(cast(ChromeSession, session), "run-a", str)
        view_b = BrowserView(cast(ChromeSession, session), "run-b", str)
        assert view_a.issued_url() == "about:blank"
        found = await view_a.find("Go", ApprovedRead(_SHOP_URL, False))
        assert "[ref=e2]" in found
        # The tools layer gates act on the issued URL and ref: both must
        # answer for the page the find just read.
        assert view_a.issued_url() == _SHOP_URL
        ref = view_a.issued_ref("e2")
        assert ref is not None
        assert (ref.role, ref.name) == ("button", "Go")
        # Another run's view is untouched by it.
        assert view_b.issued_url() == "about:blank"
        assert view_b.issued_ref("e2") is None
        # The diff base is untouched: the view after the act is the full
        # view, not a diff against the find.
        acted = await view_a.act([Step(action="click", ref="e2")])
        assert "step 1 click: ok" in acted
        assert "# viewport 1280x800" in acted
        assert "changed since" not in acted

    asyncio.run(run())


def test_a_find_on_another_page_drops_the_refs_of_the_first() -> None:
    async def run() -> None:
        session = _FakeSession({"run-a": (_SHOP_URL, _SHOP)})
        view = BrowserView(cast(ChromeSession, session), "run-a", str)
        await view.find("Go", ApprovedRead(_SHOP_URL, False))
        await view.find("main", ApprovedRead(_SHOP_URL, False))
        assert view.issued_ref("e2") is not None
        session.pages["run-a"] = (_BANK_URL, _BANK)
        await view.find("Pay", ApprovedRead(_BANK_URL, False))
        assert view.issued_url() == _BANK_URL
        assert view.issued_ref("e2") is None
        assert view.issued_ref("e3") is not None

    asyncio.run(run())


def test_reading_the_token_does_not_forget_the_view() -> None:
    """The validity token is read without side effects: reading it
    twice changes nothing, and the issued refs survive the reads.
    The old epoch getter bumped and forgot on a generation change."""

    async def run() -> None:
        session = _FakeSession({"run-a": (_SHOP_URL, _SHOP)})
        view = BrowserView(cast(ChromeSession, session), "run-a", str)
        await view.find("Go", ApprovedRead(_SHOP_URL, False))
        session.generations["run-a"] = 1
        assert view.token() == view.token()
        session.generations["run-a"] = 0
        assert view.issued_ref("e2") is not None
        # A generation change is seen where the refs are used: they go.
        session.generations["run-a"] = 1
        assert view.issued_ref("e2") is None
        assert view.issued_url() == "about:blank"

    asyncio.run(run())


class _Service:
    """The slice of BrowserService BrowserTools.act uses."""

    def __init__(self, view: BrowserView) -> None:
        self._view = view
        self._lock = asyncio.Lock()
        self.engine_ports = frozenset({8770})

    def actions(self, run_id: str) -> asyncio.Lock:
        return self._lock

    def view(self, run_id: str, redact: object) -> BrowserView:
        return self._view

    async def session(self) -> None:
        return None


def test_a_page_change_during_plan_is_reported_as_changed() -> None:
    """The plan records the token at its start: a generation change
    during the planning awaits is reported as changed instead of
    being absorbed, and the act never runs."""

    async def run() -> None:
        session = _FakeSession({"run-a": (_SHOP_URL, _SHOP)})
        view = BrowserView(cast(ChromeSession, session), "run-a", str)
        await view.find("Go", ApprovedRead(_SHOP_URL, False))
        session.bump_in_plan = True
        tools = BrowserTools(cast(BrowserService, _Service(view)), FullAutoGate())
        result = await tools.act(
            RunContext("run-a", "full_auto", None, "chat-a", ConversationTaint(False)),
            {"steps": [{"action": "click", "ref": "e2"}]},
        )
        assert result.is_error
        assert result.text == TARGET_CHANGED
        assert not session.acted

    asyncio.run(run())
