"""Integration test: a large attachment is never held whole in memory.

Task 574 review H2: the engine read a 200 MiB video fully into memory on
upload (the staged body read back for validation, then written out again)
and on download (``read_bytes`` with no ``Range``). The video path is now
file-to-file — sniffed from its first bytes, renamed into place, streamed
back — and every other kind is refused by its own size limit from the
streamed byte count, before any whole-body read.
"""

from pathlib import Path
from uuid import uuid4

import pytest

from maxd.settings import Settings
from maxd.store.attachment_files import StagedUpload
from support.attachments import jpeg, pdf, video
from support.attachments_api import RecordingProvider, client_for, conversation, put_upload


def _never_read_whole(self: StagedUpload) -> bytes:
    raise AssertionError("the staged body was read whole")


def test_a_large_video_round_trips_without_being_read_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The staged body may not be read back, nor the download read whole.

    Idempotency is unchanged: the same id and body replay (200), other
    bytes under the id conflict (409), the hash taken while streaming.
    """
    monkeypatch.setattr(StagedUpload, "read_all", _never_read_whole)
    client = client_for(Settings(data_dir=tmp_path), RecordingProvider())
    clip = video() + bytes(range(256)) * 32768  # 8 MiB past the ftyp box
    with client:
        chat = conversation(client)
        key = uuid4()
        created = put_upload(client, chat, clip, "clip.mp4", key)
        assert created.status_code == 201, created.text
        assert put_upload(client, chat, clip, "clip.mp4", key).status_code == 200
        other = clip[:-1] + bytes((clip[-1] ^ 1,))
        assert put_upload(client, chat, other, "clip.mp4", key).status_code == 409
        # A replay whose stored file is gone renames the staged file in.
        (tmp_path / "attachments" / str(key)).unlink()
        assert put_upload(client, chat, clip, "clip.mp4", key).status_code == 200

        def _never_read_bytes(self: Path) -> bytes:
            raise AssertionError("the stored file was read whole")

        with monkeypatch.context() as patch:
            patch.setattr(Path, "read_bytes", _never_read_bytes)
            read = client.get(f"/v1/attachments/{key}")
            assert read.status_code == 200
            assert read.headers["content-type"] == "video/mp4"
            assert read.headers["x-content-type-options"] == "nosniff"
            assert read.headers["content-length"] == str(len(clip))
            assert read.content == clip
            part = client.get(f"/v1/attachments/{key}", headers={"Range": "bytes=0-99"})
            assert part.status_code == 206
            assert part.headers["content-range"] == f"bytes 0-99/{len(clip)}"
            assert part.content == clip[:100]


def test_an_oversized_photo_or_pdf_is_refused_without_being_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The streaming cap is a video's, so a photo or PDF past its own limit
    is refused by size, with that limit, before any whole-body read."""
    monkeypatch.setattr(StagedUpload, "read_all", _never_read_whole)
    monkeypatch.setattr("maxd.attachments.prepare.MAX_IMAGE_UPLOAD_BYTES", 64)
    monkeypatch.setattr("maxd.attachments.prepare.MAX_PDF_BYTES", 64)
    client = client_for(Settings(data_dir=tmp_path), RecordingProvider())
    with client:
        chat = conversation(client)
        photo = put_upload(
            client, chat, jpeg(4, 4, metadata=False) + b"\x00" * 200, "photo.jpg", uuid4()
        )
        assert photo.status_code == 413
        assert photo.json()["detail"] == {"code": "attachment_too_large", "limit_bytes": 64}
        document = put_upload(client, chat, pdf(1) + b"\x00" * 200, "report.pdf", uuid4())
        assert document.status_code == 413
        assert document.json()["detail"] == {"code": "attachment_too_large", "limit_bytes": 64}
        root = tmp_path / "attachments"
        assert (list(root.glob("*")) if root.is_dir() else []) == []


def test_a_video_refused_by_the_quota_leaves_no_staged_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The published staged file is unlinked on a 507, not left as an orphan."""
    monkeypatch.setattr("maxd.store.attachments.MAX_STORED_BYTES", 10)
    client = client_for(Settings(data_dir=tmp_path), RecordingProvider())
    with client:
        chat = conversation(client)
        refused = put_upload(client, chat, video() + b"\x00" * 200, "clip.mp4", uuid4())
        assert refused.status_code == 507
        root = tmp_path / "attachments"
        assert (list(root.glob("*")) if root.is_dir() else []) == []
