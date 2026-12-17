"""Video metadata from ISO-BMFF boxes, read by seeking (task 871, slice 3).

Malformed or missing is no metadata, never a failed listing.
"""

import logging
import struct
from pathlib import Path

import pytest

from maxd.attachments.video import VideoMetadata, probe_video


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", len(payload) + 8, kind) + payload


def _mp4() -> bytes:
    # mvhd v0 (600 timescale, 7500 duration); tkhd ends 16.16 fixed point.
    mvhd = _box(b"mvhd", struct.pack(">4sIIII", b"\0" * 4, 0, 0, 600, 7500) + b"\0" * 80)
    tkhd = _box(b"tkhd", b"\0" * 84 + struct.pack(">II", 1920 << 16, 1080 << 16))
    moov = _box(b"moov", mvhd + _box(b"trak", tkhd))
    return _box(b"ftyp", b"isom\0\0\0\0isom") + _box(b"mdat", b"\0" * 4096) + moov


def test_probe_reads_dimensions_and_duration_past_the_media(tmp_path: Path) -> None:
    path = tmp_path / "clip.mp4"
    path.write_bytes(_mp4())
    assert probe_video(path) == VideoMetadata(1920, 1080, 12.5)


def test_probe_of_a_missing_or_malformed_file_is_no_metadata(tmp_path: Path) -> None:
    assert probe_video(tmp_path / "gone.mp4") == VideoMetadata(None, None, None)
    for name, data in (("junk.mp4", b"not boxes at all"), ("cut.mp4", _mp4()[:40])):
        path = tmp_path / name
        path.write_bytes(data)
        assert probe_video(path) == VideoMetadata(None, None, None)


def test_an_unreadable_video_is_logged_not_dropped_silently(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Lead review of patch 2002: a missing file read as no metadata with no trace."""
    with caplog.at_level(logging.WARNING, logger="maxd.attachments.video"):
        assert probe_video(tmp_path / "gone.mp4") == VideoMetadata(None, None, None)
    assert [record.message for record in caplog.records] == ["library_video_probe_failed"]
