"""Unit tests: a staged upload and the text size check that runs before decoding."""

from pathlib import Path

import pytest

from maxd.attachments.limits import MAX_TEXT_BYTES
from maxd.attachments.prepare import TooLarge, prepare
from maxd.store.attachment_files import StagedUpload


def test_a_stage_the_sweep_unlinked_still_reads_back(tmp_path: Path) -> None:
    """Review L2: a client stalled past the sweep's age lost its stage and got a 500."""
    upload = StagedUpload(tmp_path, 1024)
    upload.write(b"first half ")
    for stage in tmp_path.glob(".attachment-*.tmp"):
        stage.unlink()
    upload.write(b"second half")
    assert upload.finish() == b"first half second half"
    upload.discard()


def test_an_oversized_text_file_is_refused_before_it_is_decoded() -> None:
    """Review L6: 20 MiB was decoded twice before the 5 MiB check.

    The body holds a NUL byte, so decoding first would refuse it as an
    unsupported type; the size check answers first, with its limit.
    """
    raw = b"\x00" + b"a" * MAX_TEXT_BYTES
    with pytest.raises(TooLarge) as refused:
        _ = prepare("key", "chat", "notes.txt", raw, "0" * 64)
    assert refused.value.limit_bytes == MAX_TEXT_BYTES
