"""Integration test: a message and its attachments over the real app and store.

A message is created only when every attachment is stored, in the message's
own transaction; the claim refuses an unknown, other-chat or already-claimed
id with 422 and starts no run; the run's prompt carries the file
(docs/composer-attachments.md, "Claiming", "Model input").
"""

import time
from pathlib import Path
from uuid import uuid4

import httpx

from maxd.providers.claude_cli.input import build_input
from maxd.settings import Settings
from maxd.store import RunStore, connect
from maxd.store.attachments import AttachmentStore
from support.attachments import jpeg, pdf, png, text_file
from support.attachments_api import RecordingProvider, client_for, go_provider
from support.attachments_api import conversation as _conversation
from support.attachments_api import upload as _upload
from support.attachments_api import wait_finished as _wait_finished


def _client(tmp_path: Path, provider: RecordingProvider) -> tuple[Settings, httpx.Client]:
    settings = Settings(data_dir=tmp_path)
    return settings, client_for(settings, provider)


def test_a_message_with_a_photo_reaches_the_run_as_an_image_block(tmp_path: Path) -> None:
    provider = RecordingProvider()
    settings, client = _client(tmp_path, provider)
    with client:
        conversation = _conversation(client)
        attachment = _upload(client, conversation, jpeg(32, 24, metadata=True), "photo.jpg")
        posted = client.post(
            f"/v1/conversations/{conversation}/messages",
            json={"text": "", "attachment_ids": [attachment]},
        )
        assert posted.status_code == 201, posted.text
        _wait_finished(settings, str(posted.json()["run_id"]))

        messages = client.get(f"/v1/conversations/{conversation}/messages").json()
        assert len(messages) == 1
        sent = messages[0]
        assert sent["text"] == "" and sent["role"] == "user"
        stored = (settings.data_dir / "attachments" / attachment).read_bytes()
        assert sent["attachments"] == [
            {
                "id": attachment,
                "kind": "image",
                "name": "photo.jpg",
                "byte_size": len(stored),
                "width": 32,
                "height": 24,
            }
        ]
        assert b"GPS SECRET" not in stored

        history = provider.calls[-1]
        assert len(history) == 1
        files = history[0].attachments
        assert [file.kind for file in files] == ["image"]
        assert files[0].data == stored
        block = build_input(history, "nonce-for-the-test")
        assert block.stream_json is True
        assert block.stdin.startswith('{"type": "user", "message": {"role": "user"')
        assert '"type": "image"' in block.stdin
        assert '"media_type": "image/jpeg"' in block.stdin
        assert "nonce-for-the-test" in block.stdin


def test_every_unclaimable_id_answers_422_and_starts_no_run(tmp_path: Path) -> None:
    provider = RecordingProvider()
    settings, client = _client(tmp_path, provider)
    with client:
        conversation = _conversation(client)
        other = _conversation(client)
        wanted = _upload(client, conversation, png(4, 4, metadata=False), "one.png")
        elsewhere = _upload(client, other, png(4, 4, metadata=False), "two.png")
        claimed = _upload(client, conversation, pdf(1), "three.pdf")
        accepted = client.post(
            f"/v1/conversations/{conversation}/messages",
            json={"text": "first", "attachment_ids": [claimed]},
        )
        assert accepted.status_code == 201
        _wait_finished(settings, str(accepted.json()["run_id"]))
        before = RunStore(settings.database_path).list_runs(conversation)

        unavailable = [
            client.post(
                f"/v1/conversations/{conversation}/messages",
                json={"text": "x", "attachment_ids": [str(uuid4())]},
            ),
            client.post(
                f"/v1/conversations/{conversation}/messages",
                json={"text": "x", "attachment_ids": [elsewhere]},
            ),
            client.post(
                f"/v1/conversations/{conversation}/messages",
                json={"text": "x", "attachment_ids": [claimed]},
            ),
        ]
        for response in unavailable:
            assert response.status_code == 422
            # Task 672: the refusal carries its machine code beside
            # the sentence, so clients never match the English.
            assert response.json() == {
                "detail": {"code": "unavailable", "error": "This attachment is not available."}
            }

        malformed = [
            client.post(
                f"/v1/conversations/{conversation}/messages",
                json={"text": "x", "attachment_ids": [wanted, wanted]},
            ),
            client.post(
                f"/v1/conversations/{conversation}/messages",
                json={"text": "x", "attachment_ids": [wanted] * 6},
            ),
            client.post(
                f"/v1/conversations/{conversation}/messages",
                json={"text": "", "attachment_ids": []},
            ),
            client.post(
                f"/v1/conversations/{conversation}/messages",
                json={"text": "x", "attachment_ids": [wanted], "surprise": True},
            ),
        ]
        assert [response.status_code for response in malformed] == [422] * len(malformed)

        assert RunStore(settings.database_path).list_runs(conversation) == before
        # The refused files stay uploadable: nothing claimed them.
        stored = client.get(f"/v1/conversations/{conversation}/messages").json()
        assert len(stored) == 1


def test_a_provider_that_cannot_read_the_file_refuses_it_by_name(tmp_path: Path) -> None:
    bodies: list[bytes] = []
    settings = Settings(data_dir=tmp_path, provider="opencode-go")
    client = client_for(settings, go_provider(bodies))
    with client:
        conversation = _conversation(client)
        photo = _upload(client, conversation, png(4, 4, metadata=False), "photo.png")
        refused = client.post(
            f"/v1/conversations/{conversation}/messages",
            json={"text": "look", "attachment_ids": [photo]},
        )
        assert refused.status_code == 422
        # Task 672: coded provider_refused, sentence kept beside it.
        detail = refused.json()["detail"]
        assert detail["code"] == "provider_refused"
        assert "opencode-go" in detail["error"]
        assert RunStore(settings.database_path).list_runs(conversation) == []

        notes = _upload(client, conversation, text_file("# Notes\nbuy milk"), "notes.md")
        posted = client.post(
            f"/v1/conversations/{conversation}/messages",
            json={"text": "summarize", "attachment_ids": [notes]},
        )
        assert posted.status_code == 201
        _wait_finished(settings, str(posted.json()["run_id"]))
        # The text file reaches Go fenced in front of the current message,
        # the only turn a Go run sends (task 374).
        [body] = bodies
        assert b"<max_attachment" in body
        assert b"# Notes\\nbuy milk" in body
        assert b"summarize" in body


def test_the_sweep_deletes_stale_uploads_and_repairs_a_broken_pair(tmp_path: Path) -> None:
    settings, client = _client(tmp_path, RecordingProvider())
    with client:
        conversation = _conversation(client)
        stale = _upload(client, conversation, png(2, 2, metadata=False), "stale.png")
        kept = _upload(client, conversation, png(2, 2, metadata=False), "kept.png")
        posted = client.post(
            f"/v1/conversations/{conversation}/messages",
            json={"text": "keep", "attachment_ids": [kept]},
        )
        assert posted.status_code == 201
        _wait_finished(settings, str(posted.json()["run_id"]))

        store = AttachmentStore(settings.database_path, settings.data_dir / "attachments")
        with connect(settings.database_path) as db, db:
            db.execute(
                "UPDATE attachments SET created_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
                (stale,),
            )
        orphan = uuid4()
        (store.root / str(orphan)).write_bytes(b"nobody owns this")
        gone = _upload(client, conversation, png(2, 2, metadata=False), "gone.png")
        store.path(gone).unlink()

        unclaimed, fileless, orphans = store.sweep(time.time())
        assert (unclaimed, fileless) == (1, 1)
        assert orphans >= 2
        assert store.get(stale) is None and not store.path(stale).exists()
        assert store.get(gone) is None
        assert not (store.root / str(orphan)).exists()
        # A claimed attachment is never touched, even when it is old.
        with connect(settings.database_path) as db, db:
            db.execute(
                "UPDATE attachments SET created_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
                (kept,),
            )
        _ = store.sweep(time.time())
        assert store.get(kept) is not None
        assert store.path(kept).is_file()


def test_deleting_a_chat_takes_its_attachments(tmp_path: Path) -> None:
    settings, client = _client(tmp_path, RecordingProvider())
    with client:
        conversation = _conversation(client)
        attachment = _upload(client, conversation, pdf(1), "report.pdf")
        posted = client.post(
            f"/v1/conversations/{conversation}/messages",
            json={"text": "read", "attachment_ids": [attachment]},
        )
        assert posted.status_code == 201
        _wait_finished(settings, str(posted.json()["run_id"]))
        store = AttachmentStore(settings.database_path, settings.data_dir / "attachments")
        assert store.path(attachment).is_file()
        assert client.delete(f"/v1/conversations/{conversation}").status_code == 204
        assert store.get(attachment) is None
        assert not store.path(attachment).exists()


def test_the_version_answer_lists_the_attachments_feature(tmp_path: Path) -> None:
    _, client = _client(tmp_path, RecordingProvider())
    with client:
        answered = client.get("/v1/version")
        assert answered.status_code == 200
        assert "attachments" in answered.json()["features"]
