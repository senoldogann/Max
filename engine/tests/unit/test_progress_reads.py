"""Read-only surface tools are observations to the watchdog (task 381).

Found in the task 381 part 4 review: ``browser_links``,
``browser_extract``, ``browser_console``, ``browser_network`` and
``desktop_search`` only read a surface, but the watchdog classed them as
action calls, so polling one for a change on an unchanged screen nudged
at the third identical result and stopped at the fifth. A tool that only
reads is an observation, like ``browser_look``; a tool that changes
something is an action.
"""

import pytest

from maxd.agent.progress import (
    HistoryEntry,
    ObservedCall,
    ObservedResult,
    history_entry,
    observe,
)
from maxd.json_types import JsonObject


def _kinds(steps: list[tuple[ObservedCall, ObservedResult]]) -> list[str]:
    history: tuple[HistoryEntry, ...] = ()
    kinds: list[str] = []
    for call, result in steps:
        kinds.append(observe(history, call, result).kind)
        history = (*history, history_entry(call, result))
    return kinds


def _web(body: str, index: int) -> str:
    """A fenced browser result as the readers return it, fresh nonce included."""
    nonce = f"{index:016x}"
    return (
        f'<web_content nonce="{nonce}" url="https://example.test/page">\n'
        f"{body}\n"
        f'</web_content nonce="{nonce}">'
    )


def _desktop(body: str, index: int) -> str:
    nonce = f"{index:016x}"
    return (
        f'App: Notes\n<untrusted-desktop nonce="{nonce}">\n{body}\n'
        f'</untrusted-desktop nonce="{nonce}">'
    )


#: Each read-only tool with the call a run makes and the unchanged result
#: it keeps returning while the screen does not change.
_READS: list[tuple[str, JsonObject, str]] = [
    ("browser_links", {"limit": 50}, "# 1 link(s) on this page\ne3  Status  https://example.test/"),
    (
        "browser_extract",
        {"records": "", "fields": {"status": ".status"}, "limit": 20},
        '# 1 record(s), one JSON object a line\n{"status": "Loading…"}',
    ),
    (
        "browser_console",
        {"level": "error", "limit": 20},
        "# no console messages or uncaught errors on this page yet",
    ),
    (
        "browser_network",
        {"needle": "api", "limit": 20},
        "# no XHR or fetch calls on this page match",
    ),
    ("desktop_search", {"app": "Notes", "query": "zebra"}, "no match for 'zebra' in Notes"),
]


@pytest.mark.parametrize(("name", "arguments", "body"), _READS)
def test_a_read_only_tool_takes_the_observation_table(
    name: str, arguments: JsonObject, body: str
) -> None:
    """Task 381 part 4: the sixth identical read nudges, the tenth
    spanning five minutes asks, the fourteenth spanning ten stops —
    the observation table, not the action counts of 3/4/5."""
    render = _desktop if name == "desktop_search" else _web
    call = ObservedCall(name, arguments)
    steps = [
        (call, ObservedResult(render(body, index), False, float(index * 50), False))
        for index in range(14)
    ]
    assert _kinds(steps) == ["ok"] * 5 + ["nudge"] * 4 + ["ask"] * 4 + ["stop"]


@pytest.mark.parametrize(("name", "arguments", "body"), _READS)
def test_a_failing_read_only_tool_keeps_the_action_counts(
    name: str, arguments: JsonObject, body: str
) -> None:
    """Task 381 part 4: a read that keeps failing is not waiting, so it
    keeps the action counts like a failing look does."""
    del body
    call = ObservedCall(name, arguments)
    steps = [(call, ObservedResult("no tab", True, float(index), False)) for index in range(5)]
    assert _kinds(steps) == ["ok", "ok", "nudge", "ask", "stop"]


def test_a_read_alternating_with_a_look_is_an_observation_cycle() -> None:
    """Task 381 part 4: polling the links and the look in turn is polling
    in alternation, so it takes the observation cycle table (nudge at
    the twelfth call), not the action cycle's fourth."""
    links = ObservedCall("browser_links", {"limit": 50})
    look = ObservedCall("browser_look", {})
    steps: list[tuple[ObservedCall, ObservedResult]] = []
    for round_index in range(6):
        steps.append(
            (
                links,
                ObservedResult(
                    _web("# no visible web links on this page", round_index),
                    False,
                    float(round_index * 20),
                    False,
                ),
            )
        )
        steps.append(
            (
                look,
                ObservedResult(
                    _web("Loading…", 100 + round_index),
                    False,
                    float(round_index * 20 + 10),
                    False,
                ),
            )
        )
    assert _kinds(steps) == ["ok"] * 11 + ["nudge"]
