"""desktop_search after a vault fill (task 354 review): the hit count must not
be an oracle on a filled value that shows up in a plain text field.

Found in the task 354 review: the search matched the query against the raw
label and value, so after ``fill_secret`` echoed into a non-secure field,
``# search: 1 match`` versus ``0 matches`` let the model grow a substring of
the secret one character at a time, though every result line was redacted.
"""

import asyncio
from time import monotonic

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.registry import JsonObject
from maxd.desktop.service import DesktopService
from maxd.desktop.view import (
    AxNode,
    DesktopView,
    Frame,
    RefTable,
    ViewLimits,
    build_view,
    search,
)
from support.gates import FullAutoGate
from unit.test_desktop_search import Driver

_SECRET = "481592"


def _code_window() -> AxNode:
    return AxNode(
        role="AXWindow",
        key=1,
        title="Google Chrome",
        frame=Frame(0, 0, 1200, 800),
        children=(
            AxNode(
                role="AXTextField",
                key=5,
                title="One-time code",
                value=_SECRET,
                frame=Frame(10, 10, 200, 28),
            ),
        ),
    )


def test_a_filled_secret_in_a_plain_field_is_no_search_oracle() -> None:
    async def scenario() -> None:
        run = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
        run.activity.add_secret(_SECRET)
        service = DesktopService(Driver(_code_window()), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            arguments: JsonObject = {"app": "test.editor", "query": "one-time"}
            label_only = await tools.call(run, "desktop_search", arguments)
            assert "# search: 1 match" in label_only.text
            assert _SECRET not in label_only.text
            for guess in ("4", "48", "1592", _SECRET):
                arguments = {"app": "test.editor", "query": f"one-time {guess}"}
                result = await tools.call(run, "desktop_search", arguments)
                assert "# search: 0 matches" in result.text, guess
                assert _SECRET not in result.text
        finally:
            await service.close()

    asyncio.run(scenario())


def _view(root: AxNode) -> DesktopView:
    view, _refs = build_view(root, ViewLimits(max_chars=100000), RefTable())
    return view


def test_search_matches_only_the_clipped_value_the_line_shows() -> None:
    hidden_tail = "x" * 120 + " zanzibar"
    root = AxNode(
        role="AXWindow",
        key=1,
        title="Notes",
        frame=Frame(0, 0, 800, 600),
        children=(
            AxNode(
                role="AXTextField",
                key=2,
                title="Body",
                value=hidden_tail,
                frame=Frame(10, 10, 400, 28),
            ),
        ),
    )
    view = _view(root)
    assert search(view, "zanzibar", 20, str) == ((), 0)
    _hits, total = search(view, "body xxx", 20, str)
    assert total == 1
