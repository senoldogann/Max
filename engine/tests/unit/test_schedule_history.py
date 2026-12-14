"""Bounded history for a scheduled run in its home chat (task 566)."""

from maxd.schedules.history import HistoryTurn, bounded_scheduled_history


def _scheduled(text: str) -> HistoryTurn:
    return HistoryTurn("user", text, True)


def _owner(text: str) -> HistoryTurn:
    return HistoryTurn("user", text, False)


def _reply(text: str) -> HistoryTurn:
    return HistoryTurn("assistant", text, False)


def test_five_or_fewer_scheduled_turns_keep_the_whole_history() -> None:
    turns = [_owner("before"), _reply("ok"), _scheduled("one"), _reply("done")]
    assert bounded_scheduled_history(turns) == turns


def test_the_sixth_run_drops_the_first_and_keeps_owner_messages_between() -> None:
    turns: list[HistoryTurn] = []
    for index in range(1, 7):
        turns.append(_scheduled(f"run {index}"))
        if index < 6:
            turns.append(_reply(f"reply {index}"))
            turns.append(_owner(f"owner {index}"))
            turns.append(_reply(f"answer {index}"))
    kept = bounded_scheduled_history(turns)
    texts = [turn.text for turn in kept]
    assert "run 1" not in texts and "reply 1" not in texts
    assert texts[0] == "run 2"
    assert texts[-1] == "run 6"
    # Owner messages between the kept turns survive.
    assert [text for text in texts if text.startswith("owner")] == [
        "owner 2",
        "owner 3",
        "owner 4",
        "owner 5",
    ]


def test_owner_messages_before_the_window_drop_with_it() -> None:
    turns = [_owner("old context"), _reply("ok")]
    for index in range(1, 7):
        turns.append(_scheduled(f"run {index}"))
        if index < 6:
            turns.append(_reply(f"reply {index}"))
    kept = bounded_scheduled_history(turns)
    assert kept[0].text == "run 2"
