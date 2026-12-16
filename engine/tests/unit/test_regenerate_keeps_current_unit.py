"""Asking a steered reply again keeps the original question whole.

Found by dot's audit of main d7a237a5 (task 740): after regenerating, the
correction that steered into the old run is the newest turn, so history
building folded the original question into the summary when the chat was
past its budget: its file went from content to a stub and its text was cut
to one summary line, losing the instruction at its end.
"""

from pathlib import Path

import pytest

from maxd.agent.history import HistoryTurn, build_history
from maxd.api.chat_history import chat_history
from maxd.store.db import connect, initialize_database
from maxd.store.history import store_history_summary
from maxd.store.message_revise import revise_message

_INSTRUCTION = "Finally, answer in exactly three bullet points."
_LONG_QUESTION = "Here is the full report to review. " + "x" * 25_000 + " " + _INSTRUCTION
_NOTE = b"quarterly figures\n"
_NOW = "2026-12-16T00:00:00+00:00"


def _seed_steered_chat(path: Path, root: Path) -> None:
    """A question with a file, a correction steered into its run, its reply."""
    initialize_database(path)
    root.mkdir(parents=True, exist_ok=True)
    (root / "note").write_bytes(_NOTE)
    with connect(path) as db:
        db.execute("INSERT INTO conversations (id, created_at) VALUES ('chat', ?)", (_NOW,))
        db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, chat_started)"
            " VALUES ('first', 'chat', 'done', ?, 1)",
            (_NOW,),
        )
        db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, chat_started,"
            " steered_into) VALUES ('steer', 'chat', 'done', ?, 1, 'first')",
            (_NOW,),
        )
        rows = (
            ("question", "user", _LONG_QUESTION, "2026-12-16T00:00:01", "first"),
            ("correction", "user", "Use the corrected figures", "2026-12-16T00:00:02", "steer"),
            ("reply", "assistant", "Done.", "2026-12-16T00:00:03", "first"),
        )
        db.executemany(
            "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id)"
            " VALUES (?, 'chat', ?, ?, ?, ?)",
            rows,
        )
        db.execute(
            "INSERT INTO attachments (id, conversation_id, message_id, kind, name, media_type,"
            " byte_size, sha256, created_at) VALUES"
            " ('note', 'chat', 'question', 'text', 'note.txt', 'text/plain', ?, 'sha', ?)",
            (len(_NOTE), _NOW),
        )


@pytest.mark.parametrize("has_watermark", [False, True])
def test_regenerating_after_a_steer_keeps_the_question_file_and_text(
    tmp_path: Path, has_watermark: bool
) -> None:
    """Found by dot's audit of main d7a237a5 (task 740): the regenerated
    run sent the question folded, its file as a stub (1 -> 0) and its
    closing instruction cut away."""
    path, root = tmp_path / "max.db", tmp_path / "attachments"
    _seed_steered_chat(path, root)
    if has_watermark:
        # Legacy summaries could cover part of the current group (task 784).
        store_history_summary(path, "chat", "- user: Here is the full report…", "question")
    run_id = revise_message(path, root, "chat", "reply", None, "claude-subscription", None)
    assert run_id is not None
    with connect(path) as db:
        # The queue claims the run before it builds the history.
        db.execute("UPDATE runs SET status = 'running', chat_started = 1 WHERE id = ?", (run_id,))

    history = chat_history(path, root, "chat", run_id)

    assert [message.role for message in history] == ["user", "user"]
    question, correction = history
    assert question.text == _LONG_QUESTION
    assert question.text.endswith(_INSTRUCTION)
    assert [attachment.data for attachment in question.attachments] == [_NOTE]
    assert correction.text == "Use the corrected figures"


def test_the_current_input_unit_never_folds() -> None:
    """Found by dot's audit of main d7a237a5 (task 740): only the newest
    turn was kept from folding, not the question it corrects.

    Expectation changed by task 784: no summary when the current input alone
    exceeds the budget."""
    turns = [
        HistoryTurn("old", "user", "o" * 30_000),
        HistoryTurn("question", "user", "q" * 30_000, current=True),
        HistoryTurn("correction", "user", "fix", current=True),
    ]
    window = build_history(turns, None, None)
    assert window.summary_through == "old"
    # The current input alone can exceed the budget; no summary adds to it.
    assert window.summary is not None
    assert [message.text for message in window.messages] == ["q" * 30_000, "fix"]
