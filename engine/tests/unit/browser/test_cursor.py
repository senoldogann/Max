"""Unit tests for Max's pointer overlay, without a browser (task 608).

The overlay's script is a string the driver hands to CDP, so its look and the
values it carries are checked here; the real Chromium behaviour (position,
hit test, shadow root, reduced motion, screenshots) is in
``tests/integration/test_browser_cursor.py``.
"""

import asyncio
import json
from collections.abc import Callable
from typing import cast

import pytest
from playwright.async_api import CDPSession, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.act import CURSOR_ACTIONS, CURSOR_LABELS
from maxd.browser.driver.cursor import (
    CURSOR_TIMEOUT_S,
    CURSOR_WORLD,
    PageCursor,
    overlay_script,
)

HOST = "max-cursor-0f1e2d3c"


def _state_of(script: str) -> dict[str, object]:
    """The JSON state the script was built from."""
    return cast(dict[str, object], json.loads(script[script.rindex(")(") + 2 : -1]))


def _last_state(cdp: "_FakeCDP") -> dict[str, object]:
    """The state of the last overlay draw this CDP session saw."""
    for method, params in reversed(cdp.calls):
        if method == "Runtime.evaluate":
            return _state_of(cast(str, params["expression"]))
    raise AssertionError("the overlay was never drawn")


class _FakeCDP:
    """A CDP session that records calls; ``silent`` never answers one."""

    def __init__(self, silent: bool = False) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.events: dict[str, list[Callable[[object], None]]] = {}
        self.detached = False
        self.fail_evaluate = False
        self._silent = silent

    async def send(self, method: str, params: dict[str, object]) -> dict[str, object]:
        self.calls.append((method, params))
        if self._silent:
            await asyncio.sleep(30)
        if method == "Runtime.evaluate" and self.fail_evaluate:
            raise PlaywrightError("the page did not answer Runtime.evaluate")
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": "FRAME"}}}
        if method == "Page.createIsolatedWorld":
            return {"executionContextId": 7}
        return {}

    def on(self, event: str, handler: Callable[[object], None]) -> None:
        self.events.setdefault(event, []).append(handler)

    async def detach(self) -> None:
        self.detached = True


class _FakeContext:
    def __init__(self, cdp: _FakeCDP) -> None:
        self._cdp = cdp

    async def new_cdp_session(self, page: Page) -> CDPSession:
        return cast(CDPSession, self._cdp)


class _FakePage:
    def __init__(self, cdp: _FakeCDP) -> None:
        self.context = _FakeContext(cdp)


def _page(cdp: _FakeCDP) -> Page:
    return cast(Page, _FakePage(cdp))


async def _attached(cdp: _FakeCDP) -> tuple[PageCursor, Page]:
    """A cursor with its overlay attached to one page."""
    page = _page(cdp)
    cursor = PageCursor()
    cursor.track_later(page)
    # The first move waits for the attach it needs, so no sleep is needed.
    await cursor.move(page, 1.0, 1.0, "click")
    return cursor, page


def test_the_script_carries_the_point_the_label_and_the_badge() -> None:
    state = _state_of(overlay_script(HOST, 260.5, 320.0, "click", visible=True, badge=True))

    assert state == {
        "host": HOST,
        "x": 260.5,
        "y": 320.0,
        "label": "click",
        "visible": True,
        "badge": True,
        "install": False,
    }


def test_the_script_installs_once_per_document() -> None:
    """The install script and a redraw after a navigation must not fight."""
    script = overlay_script(HOST, install=True)

    assert _state_of(script)["install"] is True
    assert "if (state.install && globalThis.__maxCursorRoot)" in script


def test_the_script_draws_the_task_607_look() -> None:
    script = overlay_script(HOST, 10.0, 10.0, "click", visible=True)

    # The arrow: Max blue from top to bottom, a white rim and a soft halo.
    assert 'stop-color="#7FC0FF"' in script
    assert 'stop-color="#2F6FDE"' in script
    assert 'stop-color="#1E4FB8"' in script
    assert 'stroke="#fff"' in script
    assert 'fill="url(#max-g)"' in script
    assert ".halo{" in script and "radial-gradient(" in script
    # The label and the click ring.
    assert '<span class="label"></span>' in script
    assert ".ring.on{animation:max-ring .38s ease-out}" in script
    # The badge.
    assert '<div class="badge">Max bu sekmede ' in script
    # One closed shadow root, no hit, no layout, on top.
    assert 'attachShadow({mode: "closed"})' in script
    assert 'setAttribute("aria-hidden", "true")' in script
    assert "pointer-events:none" in script
    assert "z-index:2147483647" in script
    # Step and page text reach the page as text, never as markup.
    assert "root.label.textContent = state.label" in script


def test_reduced_motion_turns_the_sway_the_halo_and_the_ring_off() -> None:
    script = overlay_script(HOST, 10.0, 10.0, "click", visible=True)

    assert "@keyframes max-sway" in script
    assert "@keyframes max-halo" in script
    assert "@keyframes max-ring" in script
    # The rule is one CSS text split over two JS lines, so check both parts.
    assert '"@media (prefers-reduced-motion: reduce){.wrap,.arrow,.halo,.ring{"' in script
    assert '"animation:none!important;transition:none!important}}"' in script


def test_every_step_with_a_point_has_a_label() -> None:
    point_steps = CURSOR_ACTIONS | {"click_at", "drag_at"}

    assert set(CURSOR_LABELS) == point_steps
    for label in CURSOR_LABELS.values():
        assert " " not in label and label == label.lower()


def test_the_label_is_the_look_s_word_for_the_step() -> None:
    assert CURSOR_LABELS["click"] == "click"
    assert CURSOR_LABELS["click_at"] == "click"
    assert CURSOR_LABELS["drag_at"] == "drag"
    assert CURSOR_LABELS["type"] == "type"
    assert CURSOR_LABELS["select"] == "select"
    assert CURSOR_LABELS["scroll"] == "scroll"


def test_a_key_press_a_wait_and_a_hoverless_step_have_no_point() -> None:
    assert "press" not in CURSOR_LABELS
    assert "wait_for" not in CURSOR_LABELS


def test_the_state_lives_in_max_s_own_world() -> None:
    assert CURSOR_WORLD == "max-agent-cursor"


def test_the_bound_is_short_enough_for_a_step() -> None:
    """docs/architecture/browser.md: decoration never holds a step."""
    assert 0.05 <= CURSOR_TIMEOUT_S <= 0.5


def test_the_pointer_moves_with_the_step_label() -> None:
    async def run() -> None:
        cdp = _FakeCDP()
        cursor, page = await _attached(cdp)
        await cursor.move(page, 260.0, 320.0, "click")

        state = _last_state(cdp)
        assert (state["x"], state["y"]) == (260.0, 320.0)
        assert state["label"] == "click"
        assert state["visible"] is True and state["badge"] is True

    asyncio.run(run())


def test_the_host_is_a_random_element_name_per_session() -> None:
    async def run() -> None:
        first, second = _FakeCDP(), _FakeCDP()
        await _attached(first)
        await _attached(second)

        host = cast(str, _last_state(first)["host"])
        other = cast(str, _last_state(second)["host"])
        assert host.startswith("max-cursor-")
        assert len(host) == len("max-cursor-") + 8
        assert host != other

    asyncio.run(run())


def test_a_point_far_outside_a_screen_is_bounded() -> None:
    async def run() -> None:
        cdp = _FakeCDP()
        cursor, page = await _attached(cdp)
        await cursor.move(page, 1e9, -1e9, "click")

        state = _last_state(cdp)
        assert (state["x"], state["y"]) == (10000.0, -10000.0)

    asyncio.run(run())


def test_a_click_rings_at_the_pointer() -> None:
    async def run() -> None:
        cdp = _FakeCDP()
        cursor, page = await _attached(cdp)
        await cursor.ripple(page)

        method, params = cdp.calls[-1]
        assert method == "Runtime.evaluate"
        assert "maxCursorRipple" in cast(str, params["expression"])

    asyncio.run(run())


def test_hide_takes_the_pointer_and_the_badge_out() -> None:
    async def run() -> None:
        cdp = _FakeCDP()
        cursor, page = await _attached(cdp)
        await cursor.hide(page)

        state = _last_state(cdp)
        assert state["visible"] is False and state["badge"] is False

    asyncio.run(run())


def test_a_hidden_picture_puts_the_pointer_back_afterwards() -> None:
    async def run() -> None:
        cdp = _FakeCDP()
        cursor, page = await _attached(cdp)
        async with cursor.hidden(page):
            assert _last_state(cdp)["visible"] is False

        state = _last_state(cdp)
        assert state["visible"] is True and state["badge"] is True
        assert (state["x"], state["y"]) == (1.0, 1.0)

    asyncio.run(run())


def test_a_closed_tab_detaches_its_session_and_has_no_pointer() -> None:
    async def run() -> None:
        cdp = _FakeCDP()
        cursor, page = await _attached(cdp)
        await cursor.forget(page)
        before = len(cdp.calls)

        await cursor.move(page, 5.0, 5.0, "click")
        assert cdp.detached
        assert cdp.calls[before:] == []

    asyncio.run(run())


def test_a_silent_page_never_raises_and_never_draws() -> None:
    """The 250 ms bound is a no-op for the step, not an error in it."""

    async def run() -> None:
        cdp = _FakeCDP(silent=True)
        cursor, page = await _attached(cdp)
        await cursor.move(page, 5.0, 5.0, "click")
        await asyncio.sleep(CURSOR_TIMEOUT_S * 2)

        # The attach gave up on its first call, so no pointer was ever drawn.
        assert [method for method, _ in cdp.calls] == ["Page.enable"]

    asyncio.run(run())


def test_a_page_that_never_attached_has_no_pointer() -> None:
    async def run() -> None:
        cdp = _FakeCDP()
        cursor = PageCursor()
        page = _page(cdp)

        await cursor.move(page, 5.0, 5.0, "click")
        await cursor.hide(page)
        await cursor.ripple(page)
        assert cdp.calls == []

    asyncio.run(run())


def test_a_draw_that_fails_does_not_fail_its_step() -> None:
    async def run() -> None:
        cdp = _FakeCDP()
        cursor, page = await _attached(cdp)
        cdp.fail_evaluate = True

        # The page's silence is the page's problem: the step goes on.
        await cursor.move(page, 5.0, 5.0, "click")
        await cursor.ripple(page)
        await cursor.hide(page)

    asyncio.run(run())


@pytest.mark.parametrize("script", [overlay_script(HOST), overlay_script(HOST, install=True)])
def test_the_script_is_one_expression(script: str) -> None:
    """A script CDP can evaluate as it stands: one call, no statements."""
    assert script.startswith("((")
    assert script.endswith(")")
    assert _state_of(script)["host"] == HOST


def test_forgetting_a_tab_whose_attach_is_under_way_leaves_no_layer() -> None:
    """dot's audit (task 724, finding 3): the tab closed while its
    cursor attach was still under way, and the late attach recreated
    the layer for a tab that no longer exists."""

    class _SlowContext:
        def __init__(self, cdp: _FakeCDP) -> None:
            self._cdp = cdp
            self.entered = asyncio.Event()
            self.release = asyncio.Event()

        async def new_cdp_session(self, page: Page) -> CDPSession:
            self.entered.set()
            await self.release.wait()
            return cast(CDPSession, self._cdp)

    async def run() -> None:
        cdp = _FakeCDP()
        page = _page(cdp)
        context = _SlowContext(cdp)
        cast(_FakePage, page).context = cast(_FakeContext, context)
        cursor = PageCursor()
        cursor.track_later(page)
        await context.entered.wait()
        await cursor.forget(page)
        context.release.set()
        # Let the cancelled attach settle; it must not insert a layer.
        for _ in range(5):
            await asyncio.sleep(0)
        assert cursor._layers == {}  # pyright: ignore[reportPrivateUsage]
        assert cursor._pending == {}  # pyright: ignore[reportPrivateUsage]
        await cursor.move(page, 5.0, 5.0, "click")
        assert cdp.calls == []

    asyncio.run(run())
