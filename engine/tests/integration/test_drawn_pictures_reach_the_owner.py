"""Drawn pictures always reach the owner, within one message's limits (review-526-r1).

A fake renderer stands in for Chromium: these are the store's and the tool's
rules, not the drawing's.
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.generate_image import GenerateImage
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.attachments.limits import MAX_IMAGE_BYTES, MAX_PER_MESSAGE
from maxd.browser.drawing import Drawing, Rendered
from maxd.providers.base import Done, Error
from maxd.store import ConversationStore, RunStore, connect, initialize_database
from maxd.store.attachments import AttachmentStore
from maxd.store.chat_queue import finish_chat_message
from maxd.store.drawn_images import DrawnImageStore
from maxd.store.runs import Run

_DRAWN_AT = datetime(2026, 12, 1, tzinfo=UTC)
_TWO_DAYS_LATER = datetime(2026, 12, 3, tzinfo=UTC).timestamp()
_ARGUMENTS: JsonObject = {"kind": "svg", "code": "<svg/>", "width": 16, "height": 16}


class _Renderer:
    """Answers every drawing with a PNG of ``size`` bytes."""

    def __init__(self, size: int) -> None:
        self._size = size

    async def render(self, drawing: Drawing) -> Rendered:
        return Rendered(b"\x89PNG" + b"\0" * (self._size - 4), b"\xff\xd8preview")


def _chat(tmp_path: Path) -> tuple[Path, Run]:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    conversation = ConversationStore(database).create_conversation("draw")
    return database, RunStore(database).create_run(conversation.id)


def _draw(tmp_path: Path, run: Run, size: int = 64) -> ToolResult:
    tool = GenerateImage(
        _Renderer(size),
        DrawnImageStore(tmp_path / "maxd.sqlite3", tmp_path / "attachments"),
        lambda: _DRAWN_AT,
    )
    context = RunContext(
        run.id, "full_auto", None, run.require_conversation_id(), ConversationTaint(False)
    )
    return asyncio.run(tool.draw(context, _ARGUMENTS))


def _store(tmp_path: Path) -> AttachmentStore:
    return AttachmentStore(tmp_path / "maxd.sqlite3", tmp_path / "attachments")


def _claimed(tmp_path: Path, run: Run) -> list[str]:
    grouped = _store(tmp_path).by_message(run.require_conversation_id())
    return [record.id for records in grouped.values() for record in records]


def test_a_picture_reaches_the_owner_when_the_reply_has_no_text(tmp_path: Path) -> None:
    """Found in review-526-r1: a chat run that drew a picture and ended with an empty
    reply wrote no message, so the picture stayed unclaimed and the sweep removed it."""
    database, run = _chat(tmp_path)
    assert not _draw(tmp_path, run).is_error
    assert finish_chat_message(database, run, Done(), "")
    reply = ConversationStore(database).list_messages(run.require_conversation_id())[-1]
    assert (reply.role, reply.text) == ("assistant", "")
    assert len(_claimed(tmp_path, run)) == 1


def test_a_failed_scheduled_run_still_hands_over_its_picture(tmp_path: Path) -> None:
    """Found in review-526-r1: the scheduled and private path also wrote no message
    without text, losing what the run drew."""
    database, run = _chat(tmp_path)
    assert not _draw(tmp_path, run).is_error
    assert RunStore(database).finish_existing_run(
        run, Error(code="interrupted", message="failed"), ""
    )
    assert len(_claimed(tmp_path, run)) == 1


def test_a_stopped_run_hands_over_its_picture(tmp_path: Path) -> None:
    """Found in review-526-r1: a run that ends without its own reply (a stop, the
    watchdog, restart recovery) left its drawn rows for the sweep."""
    database, run = _chat(tmp_path)
    assert not _draw(tmp_path, run).is_error
    assert RunStore(database).try_interrupt_run(run.id, "stopped")
    assert len(_claimed(tmp_path, run)) == 1


def test_a_run_without_text_or_pictures_still_writes_no_message(tmp_path: Path) -> None:
    database, run = _chat(tmp_path)
    assert finish_chat_message(database, run, Done(), "")
    assert ConversationStore(database).list_messages(run.require_conversation_id()) == []


def test_the_sweep_keeps_a_picture_whose_run_is_still_running(tmp_path: Path) -> None:
    """Found in review-526-r1: a run waiting over a day on an approval lost the picture
    it drew to the unclaimed sweep before its reply could claim it."""
    database, run = _chat(tmp_path)
    assert not _draw(tmp_path, run).is_error
    store = _store(tmp_path)
    assert store.sweep(_TWO_DAYS_LATER) == (0, 0, 0)
    assert finish_chat_message(database, run, Done(), "Here it is.")
    assert len(_claimed(tmp_path, run)) == 1


def test_the_sweep_removes_a_picture_drawn_after_its_run_ended(tmp_path: Path) -> None:
    database, run = _chat(tmp_path)
    assert RunStore(database).try_interrupt_run(run.id, "stopped")
    assert not _draw(tmp_path, run).is_error
    assert _store(tmp_path).sweep(_TWO_DAYS_LATER)[0] == 1


def test_a_runs_pictures_stay_within_one_messages_byte_total(tmp_path: Path) -> None:
    """Found in review-526-r1: only the count was checked, so five 5 MiB pictures made
    a 25 MiB message, past the 20 MiB any message may carry."""
    _, run = _chat(tmp_path)
    results = [_draw(tmp_path, run, MAX_IMAGE_BYTES) for _ in range(MAX_PER_MESSAGE)]
    assert [result.is_error for result in results] == [False] * 4 + [True]
    assert "20 MB" in results[-1].text
    with connect(tmp_path / "maxd.sqlite3") as db:
        assert cast(int, db.execute("SELECT COUNT(*) FROM attachments").fetchone()[0]) == 4


def test_a_device_cannot_delete_a_picture_before_its_reply_claims_it(tmp_path: Path) -> None:
    """Found in review-526-r1: DELETE /attachments/{id} removed an unclaimed drawn row,
    as it removes an upload no message claimed."""
    _, run = _chat(tmp_path)
    assert not _draw(tmp_path, run).is_error
    with connect(tmp_path / "maxd.sqlite3") as db:
        key = cast(str, db.execute("SELECT id FROM attachments").fetchone()[0])
    store = _store(tmp_path)
    assert store.delete(key) == "missing"
    assert store.path(key).is_file()
