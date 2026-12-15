"""Integration test: the per-message limits, a lost-response retry, and earlier turns.

A message's files together stay within 20 MiB and the provider's page budget,
checked before the message is stored and again in the claim transaction. A
retry of a stored message replays it. A run sends only its own message's
files; an earlier message's become a stub naming the file and its id
(docs/composer-attachments.md, "Limits", "Claiming", "Earlier turns").
"""

import time
from pathlib import Path
from uuid import uuid4

import pytest

from maxd.attachments.limits import MAX_MESSAGE_BYTES, MAX_MESSAGE_PDF_PAGES
from maxd.attachments.message_limits import MessageTooLarge
from maxd.settings import Settings
from maxd.store import RunStore, connect
from maxd.store.attachments import AttachmentStore
from maxd.store.chat_queue import accept_chat_message
from support.attachments import jpeg, pdf, text_file, video
from support.attachments_api import (
    RecordingProvider,
    client_for,
    conversation,
    go_provider,
    upload,
    wait_finished,
)


def _padded_pdf(size: int) -> bytes:
    """A one-page PDF grown to ``size`` bytes by a comment after its end."""
    body = pdf(1)
    return body + b"%" + b"x" * (size - len(body) - 2) + b"\n"


def _store(settings: Settings) -> AttachmentStore:
    return AttachmentStore(settings.database_path, settings.attachments_dir)


def test_two_files_over_the_message_total_answer_413_and_store_nothing(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, RecordingProvider()) as client:
        chat = conversation(client)
        twelve_mib = 12 * 1024 * 1024
        ids = [upload(client, chat, _padded_pdf(twelve_mib), f"{n}.pdf") for n in (1, 2)]
        refused = client.post(
            f"/v1/conversations/{chat}/messages", json={"text": "read", "attachment_ids": ids}
        )
        assert refused.status_code == 413
        assert refused.json()["detail"] == {
            "code": "attachment_message_too_large",
            "limit_bytes": MAX_MESSAGE_BYTES,
            "bytes": 2 * twelve_mib,
        }
        assert RunStore(settings.database_path).list_runs(chat) == []
        assert client.get(f"/v1/conversations/{chat}/messages").json() == []
        for key in ids:
            record = _store(settings).get(key)
            assert record is not None and record.message_id is None

        # The claim transaction holds the same total without the route's pre-check.
        with pytest.raises(MessageTooLarge):
            _ = accept_chat_message(
                settings.database_path, chat, "read", "claude-subscription", None, tuple(ids)
            )
        assert RunStore(settings.database_path).list_runs(chat) == []


def test_two_pdfs_over_the_page_budget_together_answer_413(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, RecordingProvider()) as client:
        chat = conversation(client)
        ids = [upload(client, chat, pdf(100), f"{n}.pdf") for n in (1, 2)]
        refused = client.post(
            f"/v1/conversations/{chat}/messages", json={"text": "", "attachment_ids": ids}
        )
        assert refused.status_code == 413
        assert refused.json()["detail"] == {
            "code": "attachment_message_too_many_pages",
            "limit_pages": MAX_MESSAGE_PDF_PAGES,
            "pages": 200,
        }
        assert RunStore(settings.database_path).list_runs(chat) == []
        alone = client.post(
            f"/v1/conversations/{chat}/messages", json={"text": "", "attachment_ids": ids[:1]}
        )
        assert alone.status_code == 201, alone.text


def test_a_lost_response_retry_replays_the_message_with_its_files(tmp_path: Path) -> None:
    """Review H3: the retry used to answer 422, because its files were claimed."""
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, RecordingProvider()) as client:
        chat = conversation(client)
        photo = upload(client, chat, jpeg(8, 8, metadata=False), "photo.jpg")
        body = {"text": "look", "message_id": str(uuid4()), "attachment_ids": [photo]}
        first = client.post(f"/v1/conversations/{chat}/messages", json=body)
        assert first.status_code == 201, first.text
        retry = client.post(f"/v1/conversations/{chat}/messages", json=body)
        assert retry.status_code == 201, retry.text
        assert retry.json()["run_id"] == first.json()["run_id"]

        other = upload(client, chat, jpeg(8, 8, metadata=False), "other.jpg")
        changed = client.post(
            f"/v1/conversations/{chat}/messages", json={**body, "attachment_ids": [other]}
        )
        assert changed.status_code == 409
        record = _store(settings).get(other)
        assert record is not None and record.message_id is None
        assert len(RunStore(settings.database_path).list_runs(chat)) == 1


def test_an_earlier_messages_file_reaches_a_later_run_as_a_stub(tmp_path: Path) -> None:
    """Only the answered message's files are sent; earlier ones are named by id."""
    provider = RecordingProvider()
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, provider) as client:
        chat = conversation(client)
        photo = upload(client, chat, jpeg(8, 8, metadata=False), "photo.jpg")
        first = client.post(
            f"/v1/conversations/{chat}/messages", json={"text": "", "attachment_ids": [photo]}
        )
        wait_finished(settings, str(first.json()["run_id"]))
        assert provider.calls[-1][-1].attachments[0].data is not None
        later = client.post(f"/v1/conversations/{chat}/messages", json={"text": "thanks"})
        wait_finished(settings, str(later.json()["run_id"]))
        history = provider.calls[-1]
        earlier = history[0].attachments
        assert [(item.id, item.data) for item in earlier] == [(photo, None)]
        assert history[-1].attachments == ()


def test_opencode_go_answers_in_a_chat_that_once_carried_an_image(tmp_path: Path) -> None:
    """Review M1: an earlier photo's bytes reached a text-only provider and crashed it."""
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, RecordingProvider()) as client:
        chat = conversation(client)
        photo = upload(client, chat, jpeg(8, 8, metadata=False), "photo.jpg")
        first = client.post(
            f"/v1/conversations/{chat}/messages", json={"text": "", "attachment_ids": [photo]}
        )
        wait_finished(settings, str(first.json()["run_id"]))

    bodies: list[bytes] = []
    switched = Settings(data_dir=tmp_path, provider="opencode-go")
    with client_for(switched, go_provider(bodies)) as client:
        notes = upload(client, chat, text_file("buy milk"), "notes.txt")
        later = client.post(
            f"/v1/conversations/{chat}/messages",
            json={"text": "thanks", "attachment_ids": [notes]},
        )
        assert later.status_code == 201, later.text
        wait_finished(switched, str(later.json()["run_id"]))
        # A Go run sends only the current message (task 374): the notes
        # travel fenced, and the earlier photo is not in the request at
        # all -- no bytes, no stub naming it.
        [body] = bodies
        assert b"<max_attachment" in body
        assert b"buy milk" in body
        assert photo.encode() not in body


def test_the_sweep_keeps_a_claimed_row_whose_file_is_gone(tmp_path: Path) -> None:
    """Review M3: after a restore without attachments/, the sweep erased the record."""
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, RecordingProvider()) as client:
        chat = conversation(client)
        report = upload(client, chat, pdf(1), "report.pdf")
        posted = client.post(
            f"/v1/conversations/{chat}/messages", json={"text": "", "attachment_ids": [report]}
        )
        wait_finished(settings, str(posted.json()["run_id"]))
        store = _store(settings)
        store.path(report).unlink()
        assert store.sweep(time.time()) == (0, 0, 0)
        assert store.get(report) is not None
        listed = client.get(f"/v1/conversations/{chat}/messages").json()
        assert [item["id"] for item in listed[0]["attachments"]] == [report]
        assert client.get(f"/v1/attachments/{report}").status_code == 404
        with connect(settings.database_path) as db:
            assert db.execute("SELECT count(*) FROM attachments").fetchone()[0] == 1


def test_a_claimed_video_reaches_the_run_as_a_stub_without_its_bytes(tmp_path: Path) -> None:
    """Task 574: the run is not refused and never carries the video's bytes."""
    provider = RecordingProvider()
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, provider) as client:
        chat = conversation(client)
        clip = upload(client, chat, video(), "clip.mp4")
        first = client.post(
            f"/v1/conversations/{chat}/messages",
            json={"text": "watch this", "attachment_ids": [clip]},
        )
        assert first.status_code == 201, first.text
        wait_finished(settings, str(first.json()["run_id"]))
        carried = provider.calls[-1][-1].attachments
        assert [(item.id, item.kind, item.data) for item in carried] == [(clip, "video", None)]

        later = client.post(f"/v1/conversations/{chat}/messages", json={"text": "seen it?"})
        wait_finished(settings, str(later.json()["run_id"]))
        earlier = provider.calls[-1][0].attachments
        assert [(item.id, item.kind, item.data) for item in earlier] == [(clip, "video", None)]


def test_opencode_go_runs_a_message_that_carries_a_video(tmp_path: Path) -> None:
    """Task 574: the stub is text, so a text-only provider is not refused."""
    bodies: list[bytes] = []
    settings = Settings(data_dir=tmp_path, provider="opencode-go")
    with client_for(settings, go_provider(bodies)) as client:
        chat = conversation(client)
        clip = upload(client, chat, video(), "clip.mp4")
        posted = client.post(
            f"/v1/conversations/{chat}/messages",
            json={"text": "watch this", "attachment_ids": [clip]},
        )
        assert posted.status_code == 201, posted.text
        wait_finished(settings, str(posted.json()["run_id"]))
    [body] = bodies
    assert b"Max cannot watch videos" in body
    assert b"clip.mp4" in body
    assert video() not in body


def test_videos_total_apart_from_the_files_a_run_sends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 574: one video over the non-video total passes; two over theirs refuse."""
    monkeypatch.setattr("maxd.attachments.message_limits.MAX_MESSAGE_BYTES", 10)
    monkeypatch.setattr("maxd.attachments.message_limits.MAX_MESSAGE_VIDEO_BYTES", 100)
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, RecordingProvider()) as client:
        chat = conversation(client)
        first = upload(client, chat, video() + b"\x00" * 40, "a.mp4")
        second = upload(client, chat, video() + b"\x00" * 40, "b.mp4")
        refused = client.post(
            f"/v1/conversations/{chat}/messages",
            json={"text": "both", "attachment_ids": [first, second]},
        )
        assert refused.status_code == 413
        assert refused.json()["detail"]["limit_bytes"] == 100
        alone = client.post(
            f"/v1/conversations/{chat}/messages",
            json={"text": "one", "attachment_ids": [first]},
        )
        assert alone.status_code == 201, alone.text
