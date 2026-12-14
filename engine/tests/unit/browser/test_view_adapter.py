"""Unit tests: BrowserView state around a find before any look."""

import asyncio
from collections.abc import Callable, Sequence
from typing import cast

from maxd.action_identity import ActionIdentity
from maxd.browser.driver import ActResult, ChromeSession, RawSnapshot, Step, StepResult
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.view import BrowserView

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

    def generation(self, run_id: str) -> int:
        return 0

    def notices(self, run_id: str) -> tuple[str, ...]:
        return ()

    async def approved_snapshot(self, run_id: str, approved: ApprovedRead) -> RawSnapshot:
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
        )

    async def act_checked(
        self,
        run_id: str,
        steps: Sequence[Step],
        approved: Sequence[ActionIdentity] | None,
        live: Sequence[Callable[[], bool] | None] | None,
        commits: Sequence[bool] | None,
    ) -> ActResult:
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
        view_a = BrowserView(cast(ChromeSession, session), "run-a")
        view_b = BrowserView(cast(ChromeSession, session), "run-b")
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
        view = BrowserView(cast(ChromeSession, session), "run-a")
        await view.find("Go", ApprovedRead(_SHOP_URL, False))
        await view.find("main", ApprovedRead(_SHOP_URL, False))
        assert view.issued_ref("e2") is not None
        session.pages["run-a"] = (_BANK_URL, _BANK)
        await view.find("Pay", ApprovedRead(_BANK_URL, False))
        assert view.issued_url() == _BANK_URL
        assert view.issued_ref("e2") is None
        assert view.issued_ref("e3") is not None

    asyncio.run(run())
