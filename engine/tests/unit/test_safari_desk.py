"""The Safari desk: one tab per run, its pin, and its refusals (task 634)."""

import asyncio
import functools
import json
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

import pytest

from maxd.safari.desk import SafariDesk, SafariError, safari_error
from maxd.safari.page_script import page_command


def _async(test: Callable[[], Coroutine[Any, Any, None]]) -> Callable[[], None]:
    """Run an async test in its own loop, as the engine's other async tests do."""

    @functools.wraps(test)
    def run() -> None:
        asyncio.run(test())

    return run


_PREFIX = len(page_command({})) - len("({})")


@dataclass
class Tab:
    url: str
    #: The run's marker the page holds, as sessionStorage would.
    mark: str | None = None


@dataclass
class FakeSafari:
    """One Safari window of tabs, answering the desk's script as Safari would.

    The page script's marker rule is played here: a command runs only in
    a tab holding its token, or when it adopts the tab. The real script's
    side of that rule is tested in Chromium (``test_safari_page_script``).
    """

    tabs: list[Tab] = field(
        default_factory=lambda: [Tab("https://owner.example/one"), Tab("https://a.example/start")]
    )
    current: int = 2
    window: int = 3
    calls: list[tuple[str, ...]] = field(default_factory=list)
    acted: list[str] = field(default_factory=list)
    raw: list[dict[str, object]] = field(default_factory=list)

    def place(self, index: int, **extra: object) -> str:
        urls = [tab.url for tab in self.tabs]
        body = {"window": self.window, "tab": index, "url": urls[index - 1], "tabs": urls}
        return json.dumps(body | extra)

    async def __call__(self, script: str, argv: tuple[str, ...]) -> str:
        self.calls.append(argv)
        if self.raw:
            return json.dumps(self.raw.pop(0))
        if argv[0] == "front":
            return self.place(self.current)
        if argv[0] == "open":
            return self.open(argv)
        return self.js(argv)

    def open(self, argv: tuple[str, ...]) -> str:
        index = int(argv[4]) if argv[4] else 0
        if argv[2] == "same" and 1 <= index <= len(self.tabs):
            tab = self.tabs[index - 1]
            if tab.url == argv[5] and argv[6] and tab.mark == argv[6]:
                tab.url = argv[1]
                return self.place(index, same=True)
        self.tabs.append(Tab(argv[1]))
        self.current = len(self.tabs)
        return self.place(self.current)

    def js(self, argv: tuple[str, ...]) -> str:
        index = int(argv[2])
        if int(argv[1]) != self.window or not 1 <= index <= len(self.tabs):
            return json.dumps({"gone": True})
        tab = self.tabs[index - 1]
        if argv[3] and tab.url != argv[3]:
            return json.dumps({"moved": True, "url": tab.url})
        count = argv[5:6]
        if count and count[0] and len(self.tabs) != int(count[0]):
            return json.dumps({"lost": True, "url": tab.url})
        command = json.loads(argv[4][_PREFIX + 1 : -1])
        urls = [one.url for one in self.tabs]
        if tab.mark != command["tab"] and command["adopt"] is not True:
            out: dict[str, object] = {"ok": False, "foreign": True}
        else:
            tab.mark = command["tab"]
            out = self.page(tab, command)
        return json.dumps({"url": tab.url, "tabs": urls, "out": json.dumps(out)})

    def page(self, tab: Tab, command: dict[str, Any]) -> dict[str, object]:
        if command["op"] == "read":
            return _read(tab.url)
        if command["op"] == "step":
            self.acted.append(tab.url)
            return {"ok": True, "step": {"done": True, "detail": "clicked"}}
        return {"ok": True, "url": tab.url, "ready": "complete", "text": ""}


def _read(url: str = "https://a.example/start") -> dict[str, object]:
    return {
        "ok": True,
        "page": {
            "url": url,
            "title": "A page",
            "ready": "complete",
            "elements": [
                {"ref": "s1", "role": "button", "name": "Go", "tag": "button", "mark": ""}
            ],
            "more": 0,
            "text": "Hello",
            "text_chars": 5,
        },
    }


def _allowed(url: str) -> None:
    return None


def test_an_osascript_error_is_read_by_its_number() -> None:
    assert safari_error("Not authorized. (-1743)", "js").code == "not_allowed"
    assert safari_error("Application isn't running. (-600)", "js").code == "not_running"
    off = safari_error("Error: You must enable 'Allow JavaScript from Apple Events' (8)", "js")
    assert off.code == "javascript_off"
    assert "Apple Events" in str(off)
    assert safari_error("Safari got confused (-1700)", "js").code == "refused"


@_async
async def test_the_front_tab_is_pinned_once() -> None:
    safari = FakeSafari()
    desk = SafariDesk(safari)
    first = await desk.front("run-1")
    second = await desk.front("run-1")
    assert first == second
    assert (first.window, first.tab, first.url) == (3, 2, "https://a.example/start")
    assert len(first.token) == 32 and first.layout
    assert [call[0] for call in safari.calls] == ["front"]


@_async
async def test_open_loads_a_new_tab_and_waits_for_the_page() -> None:
    safari = FakeSafari()
    desk = SafariDesk(safari)
    pin = await desk.open("run-1", "https://b.example/", _allowed)
    assert pin.opened is True and pin.url == "https://b.example/" and pin.tab == 3
    opened = next(call for call in safari.calls if call[0] == "open")
    assert opened[2] == "new"
    # The new tab took the run's marker at its first look.
    assert safari.tabs[2].mark == pin.token


@_async
async def test_a_refused_page_is_never_opened() -> None:
    safari = FakeSafari()
    desk = SafariDesk(safari)
    with pytest.raises(SafariError) as refused:
        await desk.open("run-1", "https://blocked.example/", lambda url: "the site is blocked")
    assert refused.value.code == "refused_page"
    assert safari.calls == []


@_async
async def test_a_read_returns_the_page_and_marks_the_tab() -> None:
    safari = FakeSafari()
    desk = SafariDesk(safari)
    page = await desk.read("run-1", 250, 6000, _allowed)
    assert page.elements[0].ref == "s1"
    assert desk.last_read("run-1") is page
    pin = desk.pinned("run-1")
    assert pin is not None and safari.tabs[1].mark == pin.token
    assert safari.tabs[0].mark is None


@_async
async def test_a_step_on_a_tab_that_moved_is_refused() -> None:
    safari = FakeSafari()
    desk = SafariDesk(safari)
    await desk.read("run-1", 250, 6000, _allowed)
    safari.tabs[1].url = "https://a.example/other"
    with pytest.raises(SafariError) as moved:
        await desk.step("run-1", {"action": "click", "ref": "s1"}, _allowed)
    assert moved.value.code == "page_moved"
    assert safari.acted == []


@_async
async def test_a_closed_tab_forgets_the_pin() -> None:
    safari = FakeSafari()
    desk = SafariDesk(safari)
    await desk.front("run-1")
    safari.raw.append({"gone": True})
    with pytest.raises(SafariError) as gone:
        await desk.read("run-1", 250, 6000, _allowed)
    assert gone.value.code == "tab_closed"
    assert desk.pinned("run-1") is None


@_async
async def test_the_page_text_never_reaches_a_view_unseen() -> None:
    """The page's own answer is parsed into the model before Max reads a field."""
    safari = FakeSafari()
    desk = SafariDesk(safari)
    pin = await desk.front("run-1")
    safari.tabs[1].mark = pin.token
    broken = json.dumps({"ok": True, "page": {"url": "https://a.example/start"}})
    safari.raw.append({"url": "https://a.example/start", "tabs": [], "out": broken})
    with pytest.raises(SafariError) as unreadable:
        await desk.read("run-1", 250, 6000, _allowed)
    assert unreadable.value.code == "unreadable"


@_async
async def test_a_tab_index_shift_never_reads_or_acts_on_the_owner_tab() -> None:
    """Review of task 634 (finding 3, probe test_tab_index_shift_reads_and_acts_on_owner_tab):
    the pin was a window id and a tab index; when the owner closed a tab to its
    left, the index named their mail tab, which safari_read then read, adopted
    and handed to safari_act."""
    safari = FakeSafari()
    safari.tabs.append(Tab("https://mail.example/inbox"))
    desk = SafariDesk(safari)
    await desk.read("run-1", 250, 6000, _allowed)
    # The owner closes tab 1: index 2 is now their mail tab.
    del safari.tabs[0]
    with pytest.raises(SafariError) as lost:
        await desk.read("run-1", 250, 6000, _allowed)
    assert lost.value.code == "tab_lost"
    with pytest.raises(SafariError):
        await desk.step("run-1", {"action": "click", "ref": "s1"}, _allowed)
    assert safari.acted == []
    assert safari.tabs[1].mark is None
    pin = desk.pinned("run-1")
    assert pin is not None and pin.url == "https://a.example/start"


@_async
async def test_open_never_loads_over_the_owner_tab_after_a_shift() -> None:
    """Review of task 634 (finding 3): a pin kept ``opened`` after it followed the
    shift, so safari_open's "same" branch loaded over the owner's tab."""
    safari = FakeSafari()
    desk = SafariDesk(safari)
    pin = await desk.open("run-1", "https://b.example/", _allowed)
    # The owner closes tab 1 and opens another tab with the same address at the old index.
    del safari.tabs[0]
    safari.tabs.insert(pin.tab - 1, Tab("https://b.example/"))
    owner = safari.tabs[pin.tab - 1]
    again = await desk.open("run-1", "https://c.example/", _allowed)
    assert owner.url == "https://b.example/" and owner.mark is None
    assert again.tab == len(safari.tabs) and safari.tabs[-1].url == "https://c.example/"
    assert next(call for call in reversed(safari.calls) if call[0] == "open")[2] == "same"


@_async
async def test_open_loads_the_run_tab_again_while_it_is_marked() -> None:
    safari = FakeSafari()
    desk = SafariDesk(safari)
    first = await desk.open("run-1", "https://b.example/", _allowed)
    second = await desk.open("run-1", "https://c.example/", _allowed)
    assert second.tab == first.tab and second.token == first.token
    assert len(safari.tabs) == 3 and safari.tabs[2].url == "https://c.example/"


@_async
async def test_the_run_tab_that_went_to_another_site_is_kept() -> None:
    """A cross-site navigation drops the page's marker; the window's other tabs
    standing as they were is what still names the run's tab."""
    safari = FakeSafari()
    desk = SafariDesk(safari)
    await desk.read("run-1", 250, 6000, _allowed)
    safari.tabs[1] = Tab("https://login.other.example/")
    page = await desk.read("run-1", 250, 6000, _allowed)
    assert page.url == "https://login.other.example/"


@dataclass
class RacingSafari(FakeSafari):
    """Runs ``hook`` once, right after the first answer that says the tab is foreign."""

    hook: Callable[[FakeSafari], object] | None = None

    def js(self, argv: tuple[str, ...]) -> str:
        said = super().js(argv)
        out = json.loads(said).get("out")
        if self.hook is not None and out and json.loads(out).get("foreign"):
            hook, self.hook = self.hook, None
            hook(self)
        return said


@_async
async def test_a_takeover_that_meets_a_move_never_lands_on_the_owner_tab() -> None:
    """Found in recheck-634-r2 (probe test_adopt_survives_a_move_onto_the_owner_tab):
    the takeover was decided on one answer, and when the owner closed a tab to the
    left before the next call, the desk followed the address now at the index and
    took the owner's mail tab over without checking the other tabs again."""
    safari = RacingSafari()
    safari.tabs.append(Tab("https://mail.example/inbox"))
    desk = SafariDesk(safari)
    await desk.read("run-1", 250, 6000, _allowed)
    safari.tabs[1] = Tab("https://login.other.example/")  # cross-site: the marker is gone
    safari.hook = lambda s: s.tabs.pop(0)  # the owner closes tab 1 meanwhile
    with pytest.raises(SafariError) as lost:
        await desk.read("run-1", 250, 6000, _allowed)
    assert lost.value.code == "tab_lost"
    assert [tab.mark for tab in safari.tabs] == [None, None]


@_async
async def test_the_takeover_call_checks_the_other_tabs_again() -> None:
    """Found in recheck-634-r2 (finding 1): the window's other tabs were compared
    only on the foreign answer, never on the call that takes the tab over, so a
    change between the two went unseen."""
    safari = RacingSafari()
    desk = SafariDesk(safari)
    await desk.read("run-1", 250, 6000, _allowed)
    safari.tabs[1] = Tab("https://login.other.example/")
    safari.hook = lambda s: s.tabs.append(Tab("https://owner.example/new"))
    with pytest.raises(SafariError) as lost:
        await desk.read("run-1", 250, 6000, _allowed)
    assert lost.value.code == "tab_lost"


@_async
async def test_a_tab_taken_over_is_never_loaded_over() -> None:
    """Found in recheck-634-r2 (probe
    test_twin_tabs_swapped_adopts_the_owner_tab_and_open_loads_over_it): the owner
    swapped the run's tab with their own tab on the same address; the layout was
    unchanged, so the owner's tab was taken over, and safari_open then loaded over
    it. A tab taken over is never loaded over: open makes a new tab."""
    safari = FakeSafari()
    safari.tabs.append(Tab("https://b.example/"))  # the owner's own b.example tab
    desk = SafariDesk(safari)
    pin = await desk.open("run-1", "https://b.example/", _allowed)
    assert pin.tab == 4
    safari.tabs[2], safari.tabs[3] = safari.tabs[3], safari.tabs[2]  # the owner swaps them
    owner = safari.tabs[3]
    await desk.read("run-1", 250, 6000, _allowed)
    again = await desk.open("run-1", "https://c.example/", _allowed)
    assert owner.url == "https://b.example/"
    assert again.tab == len(safari.tabs) == 5 and safari.tabs[-1].url == "https://c.example/"
