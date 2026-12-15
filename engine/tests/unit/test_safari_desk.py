"""The Safari desk: one tab per run, its pin, and its refusals (task 634)."""

import asyncio
import functools
import json
from collections.abc import Callable, Coroutine
from typing import Any, cast

import pytest

from maxd.safari.desk import SafariDesk, SafariError, safari_error
from maxd.safari.types import PageRead, TabPin

FRONT = {"window": 3, "tab": 2, "url": "https://a.example/start"}


def _async(test: Callable[[], Coroutine[Any, Any, None]]) -> Callable[[], None]:
    """Run an async test in its own loop, as the engine's other async tests do."""

    @functools.wraps(test)
    def run() -> None:
        asyncio.run(test())

    return run


class FakeSafari:
    """A scripted Safari: each call answers by its operation."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.answers: dict[str, list[dict[str, object]]] = {}
        self.window = 3
        self.tab = 2
        self.url = "https://a.example/start"

    def answer(self, op: str, value: dict[str, object]) -> None:
        self.answers.setdefault(op, []).append(value)

    async def __call__(self, script: str, argv: tuple[str, ...]) -> str:
        self.calls.append(argv)
        queued = self.answers.get(argv[0], [])
        if queued:
            return json.dumps(queued.pop(0))
        if argv[0] == "js":
            return json.dumps({"url": self.url, "out": json.dumps({"ok": True})})
        if argv[0] == "where":
            return json.dumps({"ok": True, "url": self.url, "ready": "complete", "text": ""})
        if argv[0] == "front":
            return json.dumps({"window": self.window, "tab": self.tab, "url": self.url})
        if argv[0] == "open":
            self.url = argv[1]
            return json.dumps({"window": self.window, "tab": self.tab, "url": self.url})
        return json.dumps({})


def _read(url: str = "https://a.example/start") -> dict[str, object]:
    return {
        "ok": True,
        "page": {
            "url": url,
            "title": "A page",
            "ready": "complete",
            "elements": [
                {
                    "ref": "s1",
                    "role": "button",
                    "name": "Go",
                    "tag": "button",
                    "mark": "",
                }
            ],
            "more": 0,
            "text": "Hello",
            "text_chars": 5,
        },
    }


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
    assert first == second == TabPin(window=3, tab=2, url="https://a.example/start")
    assert [call[0] for call in safari.calls] == ["front"]


@_async
async def test_open_loads_a_new_tab_and_waits_for_the_page() -> None:
    safari = FakeSafari()
    safari.answer("where", {"ok": True, "url": "https://a.example/", "ready": "complete"})
    desk = SafariDesk(safari)
    pin = await desk.open("run-1", "https://a.example/", lambda url: None)
    assert pin.opened is True and pin.url == "https://a.example/"
    opened = next(call for call in safari.calls if call[0] == "open")
    assert opened[2] == "new"


@_async
async def test_a_refused_page_is_never_opened() -> None:
    safari = FakeSafari()
    desk = SafariDesk(safari)
    with pytest.raises(SafariError) as refused:
        await desk.open("run-1", "https://blocked.example/", lambda url: "the site is blocked")
    assert refused.value.code == "refused_page"
    assert safari.calls == []


@_async
async def test_a_read_returns_the_page() -> None:
    safari = FakeSafari()
    safari.answer("js", {"url": "https://a.example/start", "out": json.dumps(_read())})
    desk = SafariDesk(safari)
    page = await desk.read("run-1", 250, 6000, lambda url: None)
    assert page.elements[0].ref == "s1"
    assert desk.last_read("run-1") is page


@_async
async def test_a_step_on_a_tab_that_moved_is_refused() -> None:
    safari = FakeSafari()
    safari.answer("front", {"window": 3, "tab": 2, "url": "https://a.example/start"})
    safari.answer("js", {"moved": True, "url": "https://a.example/other"})
    desk = SafariDesk(safari)
    await desk.front("run-1")
    with pytest.raises(SafariError) as moved:
        await desk.step("run-1", {"action": "click", "ref": "s1"}, lambda url: None)
    assert moved.value.code == "page_moved"


@_async
async def test_a_closed_tab_forgets_the_pin() -> None:
    safari = FakeSafari()
    safari.answer("js", {"gone": True})
    desk = SafariDesk(safari)
    await desk.front("run-1")
    with pytest.raises(SafariError) as gone:
        await desk.read("run-1", 250, 6000, lambda url: None)
    assert gone.value.code == "tab_closed"
    assert desk.pinned("run-1") is None


@_async
async def test_the_page_text_never_reaches_a_view_unseen() -> None:
    """The page's own answer is parsed into the model before Max reads a field."""
    safari = FakeSafari()
    safari.answer(
        "js",
        {
            "url": "https://a.example/",
            "out": json.dumps({"ok": True, "page": {"url": "https://a.example/"}}),
        },
    )
    desk = SafariDesk(safari)
    with pytest.raises(SafariError) as broken:
        await desk.read("run-1", 250, 6000, lambda url: None)
    assert broken.value.code == "unreadable"
    assert cast(PageRead, object) is not None
