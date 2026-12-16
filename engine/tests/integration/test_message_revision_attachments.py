"""Editing or asking again above a message that carries an attachment.

Found in the #375 review (t3 message 3740): the cut deleted the later
messages but left their attachment rows, whose ``message_id`` foreign key
then failed the whole revision with a 500. The cut must take the cut
messages' attachment rows and files with it, like deleting the whole
conversation does.
"""

import time
from pathlib import Path

import httpx
import pytest

from maxd.settings import Settings
from maxd.store.attachments import AttachmentStore
from support.attachments import png
from support.attachments_api import RecordingProvider, client_for, wait_finished
from support.attachments_api import conversation as _conversation
from support.attachments_api import upload as _upload
from support.turns import owner_text


def _send(
    client: httpx.Client, settings: Settings, conversation: str, body: dict[str, object]
) -> None:
    posted = client.post(f"/v1/conversations/{conversation}/messages", json=body)
    assert posted.status_code == 201, posted.text
    wait_finished(settings, str(posted.json()["run_id"]))


@pytest.mark.parametrize("route", ["edit", "regenerate"])
def test_cutting_above_an_attached_message_takes_its_attachment(tmp_path: Path, route: str) -> None:
    """#375 review F1 (t3 message 3740): edit/regenerate above a PNG 500'd."""
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    with client:
        conversation = _conversation(client)
        _send(client, settings, conversation, {"text": "first"})
        attachment = _upload(client, conversation, png(4, 4, metadata=False), "later.png")
        _send(
            client,
            settings,
            conversation,
            {"text": "later", "attachment_ids": [attachment]},
        )
        path = f"/v1/conversations/{conversation}/messages"
        stored = client.get(path).json()
        assert [item["text"] for item in stored] == ["first", "later"]
        assert (settings.attachments_dir / attachment).is_file()

        body = {"text": "first, edited"} if route == "edit" else None
        revised = client.post(f"{path}/{stored[0]['id']}/{route}", json=body)
        assert revised.status_code == 201, revised.text
        wait_finished(settings, str(revised.json()["run_id"]))

        kept = client.get(path).json()
        assert [item["text"] for item in kept] == ["first, edited" if route == "edit" else "first"]
        store = AttachmentStore(settings.database_path, settings.attachments_dir)
        assert store.get(attachment) is None
        assert not (settings.attachments_dir / attachment).exists()


def test_a_cleanup_failure_after_the_commit_still_dispatches_the_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """dot's audit of main d7a237a5 (msg 6848, finding 2), task 726: an
    unlink OSError after the edit committed returned 500 and stranded the
    queued run; the orphan file is left for the sweep to retry."""
    settings = Settings(data_dir=tmp_path)
    provider = RecordingProvider()
    client = client_for(settings, provider)
    with client:
        conversation = _conversation(client)
        _send(client, settings, conversation, {"text": "first"})
        attachment = _upload(client, conversation, png(4, 4, metadata=False), "later.png")
        _send(
            client,
            settings,
            conversation,
            {"text": "later", "attachment_ids": [attachment]},
        )
        path = f"/v1/conversations/{conversation}/messages"
        stored = client.get(path).json()
        target = settings.attachments_dir / attachment
        original = Path.unlink
        failed = False

        def unlink_once(self: Path, missing_ok: bool = False) -> None:
            nonlocal failed
            if self == target and not failed:
                failed = True
                raise OSError("cleanup refused")
            original(self, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", unlink_once)
        revised = client.post(f"{path}/{stored[0]['id']}/edit", json={"text": "edited"})
        assert revised.status_code == 201, revised.text
        wait_finished(settings, str(revised.json()["run_id"]))
        kept = client.get(path).json()
        assert [item["text"] for item in kept] == ["edited"]
        assert len(provider.calls) == 3
        assert [owner_text(turn) for turn in provider.calls[-1]] == ["edited"]
        store = AttachmentStore(settings.database_path, settings.attachments_dir)
        assert store.get(attachment) is None
        assert target.is_file()
        assert store.sweep(time.time())[2] == 1
        assert not target.exists()
