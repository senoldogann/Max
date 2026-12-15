"""Unit tests: a staged upload and the text size check that runs before decoding."""

from pathlib import Path

import pytest

from maxd.attachments.limits import MAX_TEXT_BYTES
from maxd.attachments.prepare import TooLarge, prepare
from maxd.store.attachment_files import StagedUpload
from support.attachments import pdf, video


def test_a_stage_the_sweep_unlinked_still_reads_back(tmp_path: Path) -> None:
    """Review L2: a client stalled past the sweep's age lost its stage and got a 500."""
    upload = StagedUpload(tmp_path, 1024)
    upload.write(b"first half ")
    for stage in tmp_path.glob(".attachment-*.tmp"):
        stage.unlink()
    upload.write(b"second half")
    assert upload.prefix(5) == b"first"
    assert upload.read_all() == b"first half second half"
    upload.discard()


def test_publish_hands_over_the_staged_file_itself(tmp_path: Path) -> None:
    """Task 574 review H2: a video is renamed into place, never read or copied."""
    upload = StagedUpload(tmp_path, 1024)
    upload.write(b"video bytes")
    published = upload.publish()
    upload.discard()
    assert published.read_bytes() == b"video bytes"
    assert published.stat().st_mode & 0o777 == 0o600


def test_publish_copies_a_stage_the_sweep_unlinked(tmp_path: Path) -> None:
    """Task 574 review H2: the unlinked stage's bytes survive in the descriptor."""
    upload = StagedUpload(tmp_path, 1024)
    upload.write(b"first half ")
    for stage in tmp_path.glob(".attachment-*.tmp"):
        stage.unlink()
    upload.write(b"second half")
    published = upload.publish()
    upload.discard()
    assert published.read_bytes() == b"first half second half"


def test_an_oversized_text_file_is_refused_before_it_is_decoded() -> None:
    """Review L6: 20 MiB was decoded twice before the 5 MiB check.

    The body holds a NUL byte, so decoding first would refuse it as an
    unsupported type; the size check answers first, with its limit.
    """
    raw = b"\x00" + b"a" * MAX_TEXT_BYTES
    with pytest.raises(TooLarge) as refused:
        _ = prepare("key", "chat", "notes.txt", raw, "0" * 64)
    assert refused.value.limit_bytes == MAX_TEXT_BYTES


def test_a_video_over_its_limit_is_refused_with_that_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 574: the 200 MiB cap, checked without allocating 200 MiB."""
    monkeypatch.setattr("maxd.attachments.prepare.MAX_VIDEO_BYTES", 32)
    with pytest.raises(TooLarge) as refused:
        _ = prepare("key", "chat", "clip.mp4", video() + b"\x00" * 64, "0" * 64)
    assert refused.value.limit_bytes == 32


def test_a_pdf_over_its_limit_is_refused_now_the_upload_cap_is_a_videos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 574: streaming admits 200 MiB, so prepare enforces the PDF cap."""
    monkeypatch.setattr("maxd.attachments.prepare.MAX_PDF_BYTES", 32)
    with pytest.raises(TooLarge) as refused:
        _ = prepare("key", "chat", "report.pdf", pdf(1), "0" * 64)
    assert refused.value.limit_bytes == 32


def test_a_video_named_like_text_is_not_refused_as_oversized_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 574: the bytes decide; a .txt name does not shrink a video."""
    monkeypatch.setattr("maxd.attachments.prepare.MAX_TEXT_BYTES", 32)
    prepared = prepare("key", "chat", "notes.txt", video(), "0" * 64)
    assert prepared.kind == "video" and prepared.media_type == "video/mp4"
    assert prepared.width is None and prepared.height is None
