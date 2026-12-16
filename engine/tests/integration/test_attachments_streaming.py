"""Integration test: a large attachment is never held whole in memory.

Task 574 review H2: the engine read a 200 MiB video fully into memory on
upload (the staged body read back for validation, then written out again)
and on download (``read_bytes`` with no ``Range``). The video path is now
file-to-file — sniffed from its first bytes, renamed into place, streamed
back — and every other kind is refused by its own size limit from the
streamed byte count, before any whole-body read.
"""

import threading
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from maxd.settings import Settings
from maxd.store.attachment_files import StagedUpload
from support.attachments import jpeg, pdf, video
from support.attachments_api import RecordingProvider, client_for, conversation, put_upload
from support.waits import HANG_GUARD_SECONDS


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


class _BlockingWrites:
    """Staged writes that hold the first ``holds`` uploads mid-body.

    An upload is held once it has staged ``block_at`` bytes, so the
    test sees it in flight with that much on disk however the body
    was chunked; ``release`` lets every held upload finish.
    """

    def __init__(self, holds: int, block_at: int) -> None:
        self.release = threading.Event()
        self.started = [threading.Event() for _ in range(holds)]
        self._holds = holds
        self._block_at = block_at
        self._lock = threading.Lock()
        self._seen: dict[int, tuple[int, int]] = {}
        self._original = StagedUpload.write

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def write(upload: StagedUpload, chunk: bytes) -> None:
            self._write(upload, chunk)

        monkeypatch.setattr(StagedUpload, "write", write)

    def _write(self, upload: StagedUpload, chunk: bytes) -> None:
        self._original(upload, chunk)
        with self._lock:
            index, written = self._seen.get(id(upload), (len(self._seen), 0))
            written += len(chunk)
            self._seen[id(upload)] = (index, written)
            hold = index < self._holds and written >= self._block_at
            if hold:
                self.started[index].set()
        if hold:
            assert self.release.wait(HANG_GUARD_SECONDS)


def _upload_in_thread(
    client: httpx.Client, chat: str, clip: bytes, results: dict[int, httpx.Response], index: int
) -> threading.Thread:
    thread = threading.Thread(
        target=lambda: results.__setitem__(
            index, put_upload(client, chat, clip, "clip.mp4", uuid4())
        )
    )
    thread.start()
    return thread


def test_parallel_uploads_over_the_device_bound_answer_429(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 646: admission had no concurrency bound, so a device could
    stage a whole video per parallel upload before any quota check.
    Two in flight is the bound; the third answers 429, and the places
    come back as the held uploads settle."""
    writes = _BlockingWrites(holds=2, block_at=1)
    writes.install(monkeypatch)
    client = client_for(Settings(data_dir=tmp_path), RecordingProvider())
    clip = video() + b"\x00" * 200
    with client:
        chat = conversation(client)
        results: dict[int, httpx.Response] = {}
        threads = [_upload_in_thread(client, chat, clip, results, i) for i in range(2)]
        try:
            for started in writes.started:
                assert started.wait(HANG_GUARD_SECONDS)
            over = put_upload(client, chat, clip, "clip.mp4", uuid4())
            assert over.status_code == 429
        finally:
            writes.release.set()
        for thread in threads:
            thread.join(HANG_GUARD_SECONDS)
        assert [results[i].status_code for i in range(2)] == [201, 201]
        assert put_upload(client, chat, clip, "clip.mp4", uuid4()).status_code == 201


def test_staged_bytes_count_toward_the_quota_while_streaming(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 646: the quota counted stored bytes only, so a second
    upload streamed in beside a staged 2.5 MiB and only the create
    step noticed. Staged bytes count now: the second upload answers
    507 mid-body, leaves no file, and the held one still stores."""
    mib = 1024 * 1024
    monkeypatch.setattr("maxd.store.attachments.MAX_STORED_BYTES", 3 * mib)
    writes = _BlockingWrites(holds=1, block_at=5 * mib // 2)
    writes.install(monkeypatch)
    client = client_for(Settings(data_dir=tmp_path), RecordingProvider())
    held_clip = video() + b"\x00" * (5 * mib // 2 - len(video()))
    with client:
        chat = conversation(client)
        results: dict[int, httpx.Response] = {}
        thread = _upload_in_thread(client, chat, held_clip, results, 0)
        try:
            assert writes.started[0].wait(HANG_GUARD_SECONDS)
            second = put_upload(
                client, chat, video() + b"\x00" * (mib - len(video())), "clip.mp4", uuid4()
            )
            assert second.status_code == 507
            assert second.json()["detail"]["limit_bytes"] == 3 * mib
        finally:
            writes.release.set()
        thread.join(HANG_GUARD_SECONDS)
        assert results[0].status_code == 201
        root = tmp_path / "attachments"
        assert len(list(root.glob("*"))) == 1
