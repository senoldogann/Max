"""Unit tests for the pure activity feed derivation."""

from maxd.activity import activity_items
from maxd.json_types import JsonObject
from maxd.store.runs import Run, RunEvent


def _run(
    run_id: str,
    status: str,
    finished_at: str | None,
    schedule_id: str | None,
) -> Run:
    return Run(
        id=run_id,
        conversation_id=f"conv-{run_id}",
        status=status,
        created_at="2026-12-10T01:00:00+00:00",
        finished_at=finished_at,
        schedule_id=schedule_id,
    )


def _event(event_id: int, run_id: str, event_type: str, data: JsonObject) -> RunEvent:
    return RunEvent(
        id=event_id,
        run_id=run_id,
        type=event_type,
        data=data,
        created_at="2026-12-10T01:00:00+00:00",
    )


def _tool(event_id: int, run_id: str, name: str) -> RunEvent:
    return _event(event_id, run_id, "tool_call", {"type": "tool_call", "id": "c", "name": name})


def test_chat_run_detail_dedupes_tool_names_in_order() -> None:
    runs = [_run("a", "done", "2026-12-10T02:00:00+00:00", None)]
    events = [
        _tool(3, "a", "browser_act"),
        _tool(1, "a", "browser_navigate"),
        _tool(2, "a", "browser_navigate"),
        _event(4, "a", "done", {"type": "done"}),
    ]
    items = activity_items(runs, events, {"conv-a": "  Book   the\nflight "}, {})
    assert len(items) == 1
    item = items[0]
    assert item.kind == "chat"
    assert item.icon == "chat"
    assert item.title == "Book the flight"
    assert item.detail == "browser_navigate, browser_act"
    assert item.time == "2026-12-10T02:00:00+00:00"
    assert item.conversation_id == "conv-a"


def test_scheduled_run_uses_schedule_prompt_and_clock_icon() -> None:
    runs = [_run("s", "done", "2026-12-10T02:00:00+00:00", "sched-1")]
    items = activity_items(
        runs, [], {"conv-s": "stale copy"}, {"sched-1": "Check the inbox every morning"}
    )
    assert items[0].kind == "scheduled"
    assert items[0].icon == "clock"
    assert items[0].title == "Check the inbox every morning"
    assert items[0].detail == ""


def test_scheduled_run_falls_back_to_first_message_when_schedule_is_gone() -> None:
    runs = [_run("s", "done", "2026-12-10T02:00:00+00:00", "deleted")]
    items = activity_items(runs, [], {"conv-s": "Water the plants"}, {})
    assert items[0].kind == "scheduled"
    assert items[0].title == "Water the plants"


def test_failed_and_interrupted_runs_carry_the_error_message() -> None:
    runs = [
        _run("f", "error", "2026-12-10T02:00:00+00:00", None),
        _run("i", "error", "2026-12-10T03:00:00+00:00", "sched-1"),
    ]
    events = [
        _tool(1, "f", "browser_act"),
        _event(2, "f", "error", {"type": "error", "code": "transient", "message": "try again"}),
        _event(
            3,
            "i",
            "error",
            {"type": "error", "code": "interrupted", "message": "maxd stopped"},
        ),
    ]
    items = activity_items(runs, events, {"conv-f": "Do it", "conv-i": "Later"}, {})
    assert [(item.id, item.kind, item.icon, item.detail) for item in items] == [
        ("i", "interrupted", "alert", "maxd stopped"),
        ("f", "failed", "alert", "try again"),
    ]


def test_in_flight_runs_are_skipped_and_newest_comes_first() -> None:
    runs = [
        _run("old", "done", "2026-12-10T01:00:00+00:00", None),
        _run("live", "running", None, None),
        _run("queued", "queued", None, None),
        _run("new", "done", "2026-12-10T04:00:00+00:00", None),
    ]
    items = activity_items(runs, [], {}, {})
    assert [item.id for item in items] == ["new", "old"]
    assert [item.title for item in items] == ["Chat", "Chat"]


def test_long_titles_are_trimmed_to_sixty_characters() -> None:
    runs = [_run("a", "done", "2026-12-10T02:00:00+00:00", None)]
    items = activity_items(runs, [], {"conv-a": "x" * 80}, {})
    assert items[0].title == "x" * 59 + "…"
    assert len(items[0].title) == 60
