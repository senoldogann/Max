"""Integration test: a message's files keep the order the owner chose.

The history, the provider's input and a lost-response retry all follow the
``attachment_ids`` order of the send, not the order the files were uploaded
in (docs/composer-attachments.md, "Claiming").
"""

from pathlib import Path
from uuid import uuid4

from maxd.settings import Settings
from maxd.store import RunStore
from support.attachments import pdf, text_file
from support.attachments_api import (
    RecordingProvider,
    client_for,
    conversation,
    upload,
    wait_finished,
)


def test_files_keep_the_sent_order_and_a_reordered_retry_conflicts(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 760).

    Uploading B then A and sending [A, B] stored and replayed [B, A], and the
    reversed order under the same message id answered 201 for the same run.
    """
    provider = RecordingProvider()
    settings = Settings(data_dir=tmp_path)
    with client_for(settings, provider) as client:
        chat = conversation(client)
        second = upload(client, chat, pdf(1), "b.pdf")
        first = upload(client, chat, text_file("alpha"), "a.txt")
        body = {"text": "read", "message_id": str(uuid4()), "attachment_ids": [first, second]}
        posted = client.post(f"/v1/conversations/{chat}/messages", json=body)
        assert posted.status_code == 201, posted.text
        wait_finished(settings, str(posted.json()["run_id"]))

        sent = [item.id for item in provider.calls[-1][-1].attachments]
        assert sent == [first, second]
        [message] = client.get(f"/v1/conversations/{chat}/messages").json()[:1]
        assert [item["id"] for item in message["attachments"]] == [first, second]

        reordered = client.post(
            f"/v1/conversations/{chat}/messages",
            json={**body, "attachment_ids": [second, first]},
        )
        assert reordered.status_code == 409, reordered.text
        retry = client.post(f"/v1/conversations/{chat}/messages", json=body)
        assert retry.status_code == 201, retry.text
        assert retry.json()["run_id"] == posted.json()["run_id"]
        assert len(RunStore(settings.database_path).list_runs(chat)) == 1
