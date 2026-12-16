"""Asking a Mail reply notice again, and the cut's owner-row guard.

Found by dot's audit of main d7a237a5 (task 767): a reply notice is an
assistant message no run answered, posted into the drafting chat after
the turns. Regenerating it resolved the last owner message by insert
order, then cut the transcript from the notice, which placement puts
first, so all five messages were deleted, the owner row with them, and
a queued run was left answering nothing.
"""

import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.rich_items import ITEMS_SCHEMA, MAIL_REPLY_TEXT, encode_items, mail_reply_item
from maxd.settings import Settings
from maxd.store import message_revise
from maxd.store.mail_drafts import MailDraftStore, ReplyNotice
from maxd.store.message_revise import NotRevisable, revise_message
from support.attachments_api import client_for, wait_finished
from support.attachments_api import conversation as _conversation


class Replying:
    """Answers every turn with one line of text."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        del messages, system_prompt, mcp, choice
        yield TextDelta("a reply")
        yield Done()


def _send(client: httpx.Client, settings: Settings, conversation: str, text: str) -> str:
    posted = client.post(f"/v1/conversations/{conversation}/messages", json={"text": text})
    assert posted.status_code == 201, posted.text
    run_id = str(posted.json()["run_id"])
    wait_finished(settings, run_id)
    return run_id


def _deliver_notice(settings: Settings, conversation: str, run_id: str) -> None:
    """The reply sweep's write: one routed reply posted into the chat."""
    store = MailDraftStore(settings.database_path)
    store.record(conversation, run_id, "draft@mac")
    (draft,) = store.pending(datetime(2000, 1, 1, tzinfo=UTC))
    item = mail_reply_item("mail_reply@mac", "Ada", "Re: plans", "reply@mac")
    notice = ReplyNotice(MAIL_REPLY_TEXT, encode_items([item]), ITEMS_SCHEMA)
    assert store.deliver(draft, "reply@mac", notice)


def _rows(settings: Settings, conversation: str) -> tuple[int, int]:
    """The chat's message count and its queued or running runs."""
    with sqlite3.connect(settings.database_path) as db:
        messages = db.execute(
            "SELECT COUNT(*) FROM messages WHERE conversation_id = ?", (conversation,)
        ).fetchone()[0]
        runs = db.execute(
            "SELECT COUNT(*) FROM runs WHERE conversation_id = ?"
            " AND status IN ('queued', 'running')",
            (conversation,),
        ).fetchone()[0]
    return int(messages), int(runs)


def _chat_with_notice(client: httpx.Client, settings: Settings) -> tuple[str, list[str]]:
    """Two finished turns and a Mail reply notice: five messages."""
    conversation = _conversation(client)
    _send(client, settings, conversation, "first")
    second = _send(client, settings, conversation, "second")
    _deliver_notice(settings, conversation, second)
    stored = client.get(f"/v1/conversations/{conversation}/messages").json()
    assert len(stored) == 5
    return conversation, [str(item["id"]) for item in stored]


def test_regenerating_a_mail_notice_is_refused_and_keeps_every_message(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 767): asking a Mail
    notice again deleted all five messages and left a queued run."""
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, Replying()) as client:
        conversation, ids = _chat_with_notice(client, settings)
        stored = client.get(f"/v1/conversations/{conversation}/messages").json()
        (notice,) = [item["id"] for item in stored if item["text"] == MAIL_REPLY_TEXT]

        again = client.post(f"/v1/conversations/{conversation}/messages/{notice}/regenerate")

        assert again.status_code == 422, again.text
        kept = client.get(f"/v1/conversations/{conversation}/messages").json()
        assert [str(item["id"]) for item in kept] == ids
        assert _rows(settings, conversation) == (5, 0)


def test_a_cut_that_would_take_the_owner_message_rolls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by dot's audit of main d7a237a5 (task 767): the owner update
    could match zero rows and still commit the cut and a queued run.

    The guard does not trust the cut: when the resolved owner row is cut
    anyway, nothing is deleted and no run is queued.
    """
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, Replying()) as client:
        conversation, ids = _chat_with_notice(client, settings)
    owner, reply = ids[-2], ids[-1]
    original = message_revise._cut  # pyright: ignore[reportPrivateUsage]

    def cut_with_owner(
        db: sqlite3.Connection,
        conversation_id: str,
        target: message_revise._TargetRow,  # pyright: ignore[reportPrivateUsage]
        text: str | None,
    ) -> tuple[str, tuple[str, ...], str | None]:
        _, cut_ids, carry = original(db, conversation_id, target, text)
        return owner, (*cut_ids, owner), carry

    monkeypatch.setattr(message_revise, "_cut", cut_with_owner)
    with pytest.raises(NotRevisable):
        revise_message(
            settings.database_path,
            settings.attachments_dir,
            conversation,
            reply,
            None,
            settings.provider,
            settings.media_dir,
        )
    assert _rows(settings, conversation) == (5, 0)
