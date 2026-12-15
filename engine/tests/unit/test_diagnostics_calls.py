"""The sink's call sites: admission and every answered request (task 366, PR 1).

The lines are read back from a real sink on a temporary folder, so a test
proves what reaches the file, not only what a helper returns.
"""

# These tests read the two call-site helpers directly.
# pyright: reportPrivateUsage=false

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from starlette.routing import Route
from starlette.types import Scope

from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.gate_categories import line_category as _line_category
from maxd.api import message_routes
from maxd.api.listeners import _log_response
from maxd.diagnostics.current import request_id_of, set_sink, write_line
from maxd.diagnostics.lines import GateDecision, ToolStep
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink

_ID = "4e1c1d1c-0000-4000-8000-000000000001"
_HEADER = b"x-max-request-id"


def _clock() -> datetime:
    return datetime(2026, 12, 12, 14, 30, tzinfo=UTC)


@pytest.fixture
def written(tmp_path: Path) -> Iterator[Callable[[], list[dict[str, object]]]]:
    """A sink on ``tmp_path`` set as the process sink, and a reader for its lines."""

    def read() -> list[dict[str, object]]:
        path = tmp_path / SINK_FILE_NAME
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    set_sink(DiagnosticsSink(tmp_path, _clock))
    try:
        yield read
    finally:
        set_sink(None)


def _endpoint(request: object) -> None:
    """A stand-in route endpoint: these tests only read the route's template."""
    return None


def _scope(method: str, request_id: str | None, route: object | None) -> Scope:
    headers: list[tuple[bytes, bytes]] = []
    if request_id is not None:
        headers = [(_HEADER, request_id.encode())]
    scope: Scope = {"type": "http", "method": method, "headers": headers}
    if route is not None:
        scope["route"] = route
    return scope


def test_a_request_id_is_a_36_character_uuid_and_nothing_else() -> None:
    assert request_id_of(_ID) == _ID
    assert request_id_of("not-a-uuid") is None
    assert request_id_of("4e1c1d1c-0000-4000-8000-00000000000") is None
    assert request_id_of(_ID + "0") is None
    assert request_id_of(None) is None


def test_an_admission_writes_the_request_and_its_run(
    written: Callable[[], list[dict[str, object]]],
) -> None:
    message_routes._admitted_line(_ID, "run-1", "running", False)
    assert written() == [
        {
            "at": "2026-12-12T14:30:00+00:00",
            "kind": "run_admitted",
            "request_id": _ID,
            "run_id": "run-1",
            "outcome": "created",
        }
    ]


def test_a_queued_admission_says_queued(
    written: Callable[[], list[dict[str, object]]],
) -> None:
    message_routes._admitted_line(_ID, "run-2", "queued", False)
    assert [line["outcome"] for line in written()] == ["queued"]


def test_a_replayed_admission_says_replayed(
    written: Callable[[], list[dict[str, object]]],
) -> None:
    message_routes._admitted_line(_ID, "run-4", "running", True)
    assert [line["outcome"] for line in written()] == ["replayed"]


def test_an_admission_without_a_request_id_writes_nothing(
    written: Callable[[], list[dict[str, object]]],
) -> None:
    message_routes._admitted_line(None, "run-3", "running", False)
    assert written() == []


def test_an_answered_get_writes_its_line_with_the_route_template(
    written: Callable[[], list[dict[str, object]]],
) -> None:
    health = Route("/v1/health", _endpoint)
    _log_response(_scope("GET", _ID, health), 404, 0.0)
    lines = written()
    assert len(lines) == 1
    assert lines[0]["kind"] == "request_answered"
    assert lines[0]["method"] == "GET"
    assert lines[0]["route"] == "/v1/health"
    assert lines[0]["status"] == 404


def test_an_unmatched_route_is_written_as_other(
    written: Callable[[], list[dict[str, object]]],
) -> None:
    _log_response(_scope("POST", _ID, None), 404, 0.0)
    assert [line["route"] for line in written()] == ["<other>"]


def test_an_answered_request_without_an_id_writes_nothing(
    written: Callable[[], list[dict[str, object]]],
) -> None:
    _log_response(_scope("GET", None, None), 500, 0.0)
    assert written() == []


def test_an_unknown_method_writes_nothing(
    written: Callable[[], list[dict[str, object]]],
) -> None:
    _log_response(_scope("TRACE", _ID, None), 200, 0.0)
    assert written() == []


def test_every_line_of_a_run_is_found_from_the_request_id_alone(
    written: Callable[[], list[dict[str, object]]],
) -> None:
    """The report's join: the app's request id leads to the run, the run to its lines."""
    message_routes._admitted_line(_ID, "run-9", "running", False)
    write_line(ToolStep("run-9", "web_search", "ok", 1.5, None))
    _log_response(_scope("POST", _ID, None), 201, 0.0)
    lines = written()
    run_id = next(
        line["run_id"]
        for line in lines
        if line["kind"] == "run_admitted" and line["request_id"] == _ID
    )
    kinds = {line["kind"] for line in lines if line.get("run_id") == run_id}
    assert kinds == {"run_admitted", "tool_step"}
    assert [line["kind"] for line in lines if line.get("request_id") == _ID] == [
        "run_admitted",
        "request_answered",
    ]


def test_a_tool_with_no_category_writes_a_gate_line_without_one(
    written: Callable[[], list[dict[str, object]]],
) -> None:
    """A goal tool has no category, so its gate line names none instead of failing."""
    goal = ToolTarget("", "goal_list")
    assert _line_category("goal_list", goal, False) is None
    assert _line_category(
        "browser_navigate", ToolTarget("https://example.test/", "navigate"), False
    ) == ("web_browsing")
    write_line(
        GateDecision(
            "run-4",
            None,
            "goal_list",
            "allowed",
            _line_category("goal_list", goal, False),
            None,
            None,
        )
    )
    assert [line["category"] for line in written()] == [None]
