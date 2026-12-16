"""Unit tests for the pure activity feed derivation."""

from maxd.activity import (
    RESTARTED_TITLE,
    WAITING_PREFIX,
    activity_items,
    prompt_excerpt,
)
from maxd.json_types import JsonObject
from maxd.memory.consolidation import PROMPT
from maxd.recovery import INTERRUPTED_MESSAGE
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


def _items(
    runs: list[Run],
    events: list[RunEvent],
    run_prompts: dict[str, str],
    schedule_prompts: dict[str, str],
):
    """The feed with no conversation titles and no main chat."""
    return activity_items(runs, events, run_prompts, schedule_prompts, {}, None)


def test_chat_run_detail_dedupes_tool_names_in_order() -> None:
    runs = [_run("a", "done", "2026-12-10T02:00:00+00:00", None)]
    events = [
        _tool(3, "a", "browser_act"),
        _tool(1, "a", "browser_navigate"),
        _tool(2, "a", "browser_navigate"),
        _event(4, "a", "done", {"type": "done"}),
    ]
    items = _items(runs, events, {"a": "  Book   the flight\ntomorrow morning "}, {})
    assert len(items) == 1
    item = items[0]
    assert item.kind == "chat"
    assert item.icon == "chat"
    assert item.title == "Book the flight"
    assert item.title_kind == "prompt"
    assert item.detail == "browser_navigate, browser_act"
    assert item.actions == ("browsed_web",)
    assert item.state == "finished"
    assert item.approval_summary is None
    assert item.time == "2026-12-10T02:00:00+00:00"
    assert item.conversation_id == "conv-a"
    assert item.approval_id is None


def test_scheduled_run_prefers_own_message_over_live_schedule_prompt() -> None:
    """Task 773: the run's own message names it; editing the schedule
    later cannot rename a finished run."""
    runs = [_run("s", "done", "2026-12-10T02:00:00+00:00", "sched-1")]
    items = _items(
        runs, [], {"s": "Check the inbox every morning"}, {"sched-1": "Edited schedule prompt"}
    )
    assert items[0].kind == "scheduled"
    assert items[0].icon == "clock"
    assert items[0].title == "Check the inbox every morning"
    assert items[0].title_kind == "prompt"
    assert items[0].detail == ""
    assert items[0].state == "finished"
    assert items[0].approval_summary is None


def test_scheduled_run_falls_back_to_live_schedule_prompt_when_own_message_is_gone() -> None:
    runs = [_run("s", "done", "2026-12-10T02:00:00+00:00", "sched-1")]
    items = _items(runs, [], {}, {"sched-1": "Check the inbox every morning"})
    assert items[0].kind == "scheduled"
    assert items[0].title == "Check the inbox every morning"
    assert items[0].title_kind == "prompt"


def test_scheduled_run_falls_back_to_the_run_message_when_schedule_is_gone() -> None:
    runs = [_run("s", "done", "2026-12-10T02:00:00+00:00", "deleted")]
    items = _items(runs, [], {"s": "Water the plants"}, {})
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
    items = _items(runs, events, {"f": "Do it", "i": "Later"}, {})
    assert [(item.id, item.kind, item.icon, item.detail) for item in items] == [
        ("i", "interrupted", "alert", "maxd stopped"),
        ("f", "failed", "alert", "try again"),
    ]
    assert [item.state for item in items] == ["interrupted", "failed"]
    assert [item.approval_summary for item in items] == [None, None]
    # A failed or interrupted row already says what happened; its actions are empty.
    assert [item.actions for item in items] == [(), ()]


def test_in_flight_runs_show_as_running_and_newest_comes_first() -> None:
    runs = [
        _run("old", "done", "2026-12-10T01:00:00+00:00", None),
        _run("live", "running", None, None),
        _run("queued", "queued", None, None),
        _run("new", "done", "2026-12-10T04:00:00+00:00", None),
    ]
    items = _items(runs, [], {}, {})
    # Newest first; the three rows sharing one stamp order by id, newest id first.
    assert [item.id for item in items] == ["new", "queued", "old", "live"]
    assert [item.state for item in items] == ["finished", "running", "finished", "running"]
    assert [item.title for item in items] == ["Chat", "Chat", "Chat", "Chat"]
    assert [item.title_kind for item in items] == ["chat", "chat", "chat", "chat"]
    # The finished rows say Max replied; the running rows used no tool yet,
    # so they report nothing instead of claiming a reply.
    assert [item.actions for item in items] == [
        ("replied",),
        (),
        ("replied",),
        (),
    ]


def test_runs_without_a_prompt_carry_the_fallback_kind() -> None:
    runs = [
        _run("s", "done", "2026-12-10T02:00:00+00:00", "sched-1"),
        _run("c", "done", "2026-12-10T03:00:00+00:00", None),
    ]
    items = _items(runs, [], {}, {})
    assert [(item.title, item.title_kind) for item in items] == [
        ("Chat", "chat"),
        ("Scheduled work", "scheduled"),
    ]


def test_memory_tidy_run_carries_the_tidy_kind() -> None:
    runs = [_run("m", "done", "2026-12-10T02:00:00+00:00", None)]
    items = _items(runs, [], {"m": PROMPT}, {})
    assert items[0].title == "Tidy up memory"
    assert items[0].title_kind == "memory_tidy"


def test_waiting_row_without_a_prompt_carries_the_scheduled_kind() -> None:
    runs = [_run("s", "running", None, "sched-1")]
    events = [_requested(1, "s", "ap-1", "Send: click")]
    items = _items(runs, events, {}, {})
    assert items[0].title == "Scheduled work"
    assert items[0].title_kind == "scheduled"
    assert items[0].state == "waiting"


def test_long_titles_are_trimmed_to_sixty_characters() -> None:
    runs = [_run("a", "done", "2026-12-10T02:00:00+00:00", None)]
    items = _items(runs, [], {"a": "x" * 80}, {})
    assert items[0].title == "x" * 59 + "…"
    assert len(items[0].title) == 60


def test_two_runs_in_one_chat_are_named_by_what_was_asked_each_time() -> None:
    runs = [
        Run(
            id=run_id,
            conversation_id="conv-main",
            status="done",
            created_at="2026-12-10T01:00:00+00:00",
            finished_at=finished_at,
        )
        for run_id, finished_at in [
            ("a", "2026-12-10T02:00:00+00:00"),
            ("b", "2026-12-10T03:00:00+00:00"),
        ]
    ]
    items = activity_items(
        runs,
        [],
        {"a": "Book the flight", "b": "Check the weather"},
        {},
        {"conv-main": None},
        "conv-main",
    )
    assert [item.title for item in items] == ["Check the weather", "Book the flight"]
    assert [item.is_main_chat for item in items] == [True, True]
    assert [item.conversation_title for item in items] == [None, None]


def test_a_side_chat_row_carries_its_own_title() -> None:
    runs = [_run("a", "done", "2026-12-10T02:00:00+00:00", None)]
    items = activity_items(runs, [], {"a": ""}, {}, {"conv-a": "Trip planning"}, "conv-main")
    assert items[0].title_kind == "chat"
    assert items[0].conversation_title == "Trip planning"
    assert items[0].is_main_chat is False


def _interrupted(event_id: int, run_id: str, message: str) -> RunEvent:
    return _event(
        event_id,
        run_id,
        "error",
        {"type": "error", "code": "interrupted", "message": message},
    )


def test_prompt_excerpt_keeps_a_prompt_that_fits() -> None:
    assert prompt_excerpt(None) == ""
    assert prompt_excerpt("   ") == ""
    assert prompt_excerpt("  Book   the\nflight ") == "Book the flight"
    assert prompt_excerpt("x" * 80) == "x" * 80


def test_prompt_excerpt_cuts_on_a_word_boundary() -> None:
    excerpt = prompt_excerpt("kelime " * 20)
    assert excerpt == " ".join(["kelime"] * 11) + "…"
    assert len(excerpt) <= 80


def test_prompt_excerpt_cuts_turkish_text_on_a_word_boundary() -> None:
    prompt = (
        "İstanbul İzmir Ankara Bursa Antalya Eskişehir Gaziantep Konya "
        "Mersin Adana Samsun Trabzon Erzurum"
    )
    excerpt = prompt_excerpt(prompt)
    assert excerpt == "İstanbul İzmir Ankara Bursa Antalya Eskişehir Gaziantep Konya Mersin Adana…"
    assert len(excerpt) <= 80


def test_prompt_excerpt_cuts_a_single_long_word_at_the_limit() -> None:
    excerpt = prompt_excerpt("x" * 81)
    assert excerpt == "x" * 79 + "…"
    assert len(excerpt) == 80


def test_restarted_chat_run_tells_the_owner_with_the_prompt_as_detail() -> None:
    runs = [_run("r", "error", "2026-12-10T02:00:00+00:00", None)]
    events = [_interrupted(1, "r", INTERRUPTED_MESSAGE)]
    items = _items(runs, events, {"r": "Yarınki toplantıyı hazırla"}, {})
    assert len(items) == 1
    assert items[0].kind == "interrupted"
    assert items[0].icon == "alert"
    assert items[0].title == RESTARTED_TITLE
    assert items[0].title == "Max restarted before this finished"
    assert items[0].title_kind == "restarted"
    assert items[0].detail == "Yarınki toplantıyı hazırla"
    assert items[0].conversation_id == "conv-r"


def test_restarted_scheduled_run_uses_its_own_message_as_detail() -> None:
    """Task 773: a restart shows the prompt the run received, not the
    schedule's edited prompt."""
    runs = [_run("r", "error", "2026-12-10T02:00:00+00:00", "sched-1")]
    events = [_interrupted(1, "r", INTERRUPTED_MESSAGE)]
    items = _items(
        runs,
        events,
        {"r": "Her sabah gelen kutusunu kontrol et"},
        {"sched-1": "Edited next prompt"},
    )
    assert items[0].title == RESTARTED_TITLE
    assert items[0].detail == "Her sabah gelen kutusunu kontrol et"
    assert items[0].conversation_id == "conv-r"


def test_restarted_scheduled_run_falls_back_to_schedule_prompt_as_detail() -> None:
    runs = [_run("r", "error", "2026-12-10T02:00:00+00:00", "sched-1")]
    events = [_interrupted(1, "r", INTERRUPTED_MESSAGE)]
    items = _items(runs, events, {}, {"sched-1": "Her sabah gelen kutusunu kontrol et"})
    assert items[0].title == RESTARTED_TITLE
    assert items[0].detail == "Her sabah gelen kutusunu kontrol et"


def test_owner_stopped_run_does_not_read_as_a_restart() -> None:
    runs = [_run("s", "error", "2026-12-10T02:00:00+00:00", None)]
    events = [_interrupted(1, "s", "Stopped by the owner.")]
    items = _items(runs, events, {"s": "Book the flight"}, {})
    assert items[0].kind == "interrupted"
    assert items[0].title == "Book the flight"
    assert items[0].title_kind == "prompt"
    assert items[0].detail == "Stopped by the owner."


def _requested(event_id: int, run_id: str, approval_id: str, summary: str) -> RunEvent:
    return _event(
        event_id,
        run_id,
        "approval_requested",
        {
            "type": "approval_requested",
            "approval_id": approval_id,
            "category": "send",
            "summary": summary,
        },
    )


def _resolved(event_id: int, run_id: str, approval_id: str) -> RunEvent:
    return _event(
        event_id,
        run_id,
        "approval_resolved",
        {"type": "approval_resolved", "approval_id": approval_id, "status": "allowed"},
    )


def test_scheduled_run_waiting_for_an_approval_shows_the_wait() -> None:
    runs = [_run("s", "running", None, "sched-1")]
    events = [_requested(1, "s", "ap-1", 'Send: click "Send reply"')]
    items = _items(runs, events, {"s": "Check the inbox"}, {"sched-1": "Edited schedule prompt"})
    assert len(items) == 1
    item = items[0]
    assert (item.id, item.kind, item.icon) == ("s", "scheduled", "clock")
    assert item.title == "Check the inbox"
    assert item.title_kind == "prompt"
    assert item.detail == WAITING_PREFIX + 'Send: click "Send reply"'
    assert item.state == "waiting"
    assert item.approval_summary == 'Send: click "Send reply"'
    assert item.time == "2026-12-10T01:00:00+00:00"
    assert item.approval_id == "ap-1"
    assert item.actions == ()


def test_waiting_row_carries_the_last_unresolved_approval_id() -> None:
    runs = [_run("s", "running", None, "sched-1")]
    events = [
        _requested(1, "s", "ap-1", "Send: click"),
        _requested(2, "s", "ap-2", "Pay: confirm"),
        _resolved(3, "s", "ap-1"),
    ]
    items = _items(runs, events, {"s": "stale copy"}, {"sched-1": "Check the inbox"})
    assert len(items) == 1
    assert items[0].approval_id == "ap-2"
    assert items[0].detail == WAITING_PREFIX + "Pay: confirm"
    assert items[0].state == "waiting"
    assert items[0].approval_summary == "Pay: confirm"


def test_finished_row_drops_the_approval_id_once_it_resolves() -> None:
    runs = [_run("s", "done", "2026-12-10T02:00:00+00:00", "sched-1")]
    events = [
        _requested(1, "s", "ap-1", "Send: click"),
        _resolved(2, "s", "ap-1"),
        _tool(3, "s", "browser_act"),
    ]
    items = _items(runs, events, {"s": "stale copy"}, {"sched-1": "Check the inbox"})
    assert len(items) == 1
    assert items[0].kind == "scheduled"
    assert items[0].detail == "browser_act"
    assert items[0].approval_id is None
    assert items[0].state == "finished"
    assert items[0].approval_summary is None


def test_resolved_approval_leaves_a_running_row_without_the_approval_id() -> None:
    runs = [_run("s", "running", None, "sched-1")]
    events = [_requested(1, "s", "ap-1", "Send: click"), _resolved(2, "s", "ap-1")]
    items = _items(runs, events, {}, {"sched-1": "Check the inbox"})
    assert len(items) == 1
    assert items[0].state == "running"
    assert items[0].approval_id is None


def test_a_chat_run_waiting_for_an_approval_shows_as_running() -> None:
    runs = [_run("c", "running", None, None)]
    events = [_requested(1, "c", "ap-1", "Send: click")]
    items = _items(runs, events, {"c": "Book it"}, {})
    assert len(items) == 1
    assert items[0].state == "running"
    assert items[0].approval_id == "ap-1"
    assert items[0].title == "Book it"


def test_a_running_row_names_the_tools_used_so_far() -> None:
    runs = [_run("c", "running", None, None)]
    events = [_tool(1, "c", "browser_navigate"), _tool(2, "c", "browser_act")]
    items = _items(runs, events, {"c": "Book the flight"}, {})
    assert len(items) == 1
    assert items[0].state == "running"
    assert items[0].detail == "browser_navigate, browser_act"
    assert items[0].actions == ("browsed_web",)


def test_a_failed_quota_row_carries_the_reset_time() -> None:
    runs = [_run("f", "error", "2026-12-10T02:00:00+00:00", None)]
    events = [
        _event(
            1,
            "f",
            "error",
            {
                "type": "error",
                "code": "quota",
                "message": "the Claude five-hour limit is used up",
                "resets_at": 1796883000,
            },
        )
    ]
    items = _items(runs, events, {"f": "Do it"}, {})
    assert len(items) == 1
    assert items[0].state == "failed"
    assert items[0].error_code == "quota"
    assert items[0].resets_at == 1796883000


def test_a_long_waiting_detail_is_trimmed() -> None:
    runs = [_run("s", "running", None, "sched-1")]
    events = [_requested(1, "s", "ap-1", "x" * 200)]
    items = _items(runs, events, {}, {"sched-1": "Check the inbox"})
    assert len(items[0].detail) == 120
    assert items[0].detail.startswith(WAITING_PREFIX)
    assert items[0].detail.endswith("…")
    assert items[0].state == "waiting"
    # The structured summary stays raw: the apps cut the localized row
    # themselves, so no words are lost to the English prefix's length.
    assert items[0].approval_summary == "x" * 200
