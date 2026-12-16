"""The list filters and dedups before its row limit (task 739).

Found by dot's audit of main d7a237a5 (task 739): the question and blocked
reads took the newest 200 rows first and filtered afterwards, so 200 newer
unrelated cards hid an unanswered question and 200 newer failed runs hid a
chat that waits on a used-up window.
"""

from contextlib import closing
from pathlib import Path

import pytest

from maxd.needs_you import MOST_ITEMS, read_needs_you
from maxd.providers.base import Error
from maxd.rich_items import (
    ITEMS_SCHEMA,
    Card,
    QuestionItem,
    QuestionOption,
    cards_item,
    encode_items,
)
from maxd.store import ConversationStore, RunStore
from maxd.store.db import connect, initialize_database

#: Below, at and above the limit of 200.
NOISE = (MOST_ITEMS - 1, MOST_ITEMS, MOST_ITEMS + 1)


def _path(tmp_path: Path) -> Path:
    path = tmp_path / "maxd.sqlite3"
    initialize_database(path)
    return path


def _question(question: str) -> str | None:
    item = QuestionItem(
        id="call_1",
        type="question",
        question=question,
        options=[QuestionOption(id="1", label="Yes"), QuestionOption(id="2", label="No")],
    )
    return encode_items([item])


def _stamp(path: Path, table: str, row_id: str, second: int) -> None:
    """Fixed times, so "newer" is the test's choice and not the wall clock."""
    with closing(connect(path)) as db, db:
        db.execute(
            f"UPDATE {table} SET created_at = ? WHERE id = ?",
            (
                f"2026-01-01T{second // 3600:02d}:{second // 60 % 60:02d}:{second % 60:02d}+00:00",
                row_id,
            ),
        )


@pytest.mark.parametrize("noise", NOISE)
def test_newer_result_cards_never_hide_an_open_question(tmp_path: Path, noise: int) -> None:
    """Found by dot's audit of main d7a237a5 (task 739): 200 newer cards hid the question."""
    path = _path(tmp_path)
    store = ConversationStore(path)
    waiting = store.create_conversation("Pick a plan")
    asked = store.add_message(
        waiting.id,
        "assistant",
        "Which plan?",
        items_json=_question("Which plan?"),
        items_schema=ITEMS_SCHEMA,
    )
    _stamp(path, "messages", asked.id, 0)
    chat = store.create_conversation("Shopping")
    cards = encode_items([cards_item("call_2", [Card(title="Lamp", url="https://example.com")])])
    for index in range(noise):
        card = store.add_message(
            chat.id, "assistant", "Lamp", items_json=cards, items_schema=ITEMS_SCHEMA
        )
        _stamp(path, "messages", card.id, 10 + index)
    needs = read_needs_you(path)
    assert [(item.kind, item.id) for item in needs.items] == [("question", asked.id)]
    assert needs.count == 1


@pytest.mark.parametrize("noise", NOISE)
def test_one_chat_of_many_questions_is_one_row(tmp_path: Path, noise: int) -> None:
    """Found by dot's audit of main d7a237a5 (task 739): one chat's rows filled the limit."""
    path = _path(tmp_path)
    store = ConversationStore(path)
    waiting = store.create_conversation("Pick a plan")
    asked = store.add_message(
        waiting.id,
        "assistant",
        "Which plan?",
        items_json=_question("Which plan?"),
        items_schema=ITEMS_SCHEMA,
    )
    _stamp(path, "messages", asked.id, 0)
    chat = store.create_conversation("Busy chat")
    newest = ""
    for index in range(noise):
        card = store.add_message(
            chat.id,
            "assistant",
            "Again?",
            items_json=_question("Again?"),
            items_schema=ITEMS_SCHEMA,
        )
        _stamp(path, "messages", card.id, 10 + index)
        newest = card.id
    needs = read_needs_you(path)
    assert [(item.kind, item.id) for item in needs.items] == [
        ("question", asked.id),
        ("question", newest),
    ]


@pytest.mark.parametrize("noise", NOISE)
def test_newer_failed_runs_never_hide_a_blocked_chat(tmp_path: Path, noise: int) -> None:
    """Found by dot's audit of main d7a237a5 (task 739): 200 newer errors hid the blocked chat."""
    path = _path(tmp_path)
    store = ConversationStore(path)
    runs = RunStore(path)
    waiting = store.create_conversation("Summarize the inbox")
    blocked = runs.create_run(waiting.id)
    assert runs.try_end_run(blocked.id, Error(code="quota", message="The window is used up."))
    _stamp(path, "runs", blocked.id, 0)
    for index in range(noise):
        chat = store.create_conversation(None)
        run = runs.create_run(chat.id)
        assert runs.try_end_run(run.id, Error(code="interrupted", message="Stopped."))
        _stamp(path, "runs", run.id, 10 + index)
    needs = read_needs_you(path)
    assert [(item.kind, item.id) for item in needs.items] == [("blocked", blocked.id)]
    assert needs.count == 1
