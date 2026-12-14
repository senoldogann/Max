"""The stuck-upload state logs its clear before anyone can see it cleared."""

import asyncio
import logging
import threading
import time
from collections.abc import Sequence
from pathlib import Path

from playwright.async_api import FilePayload

from maxd.agent.tools.upload_plan import NamedFile, UploadPlan
from maxd.agent.tools.upload_read import TIMED_OUT, UploadFiles, stuck_upload_calls
from support.waits import HANG_GUARD_SECONDS

_LOGGER = "maxd.agent.tools.upload_read"


class _SlowRecorder(logging.Handler):
    """Records messages, pausing first so a log line written after the stuck
    set was emptied is still missing when the test looks."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        threading.Event().wait(0.1)
        self.messages.append(record.getMessage())


def test_zero_stuck_calls_means_the_clear_was_already_logged(tmp_path: Path) -> None:
    """The bug (Linux CI on PR #381, test_a_later_upload_names_the_stuck_earlier_read
    saw two clear lines): the done callback removed the last stuck call, let go
    of the lock and only then logged the clear. A test that waited for zero
    stuck calls returned in between, and the late line landed in the next
    test's log capture. The clear is now logged inside the lock, by whichever
    of the poll or the callback removes the last call."""
    held = threading.Event()

    def held_read(files: Sequence[NamedFile], cap: int) -> list[FilePayload] | str:
        held.wait(HANG_GUARD_SECONDS)
        return "read finished"

    notes = tmp_path / "notes.txt"
    notes.write_text("notes")
    info = notes.stat()
    plan = UploadPlan((), (NamedFile(notes, notes, info.st_size, info.st_dev, info.st_ino),))
    adapter = UploadFiles(tmp_path, tmp_path / "data", 1024, 5.0, 0.05, held_read)
    recorder = _SlowRecorder()
    logger = logging.getLogger(_LOGGER)
    level = logger.level
    logger.addHandler(recorder)
    logger.setLevel(logging.INFO)
    try:
        assert asyncio.run(adapter.payloads(plan)) == TIMED_OUT
        assert stuck_upload_calls() == 1
        held.set()
        deadline = time.monotonic() + HANG_GUARD_SECONDS
        while stuck_upload_calls():
            assert time.monotonic() < deadline
            time.sleep(0.001)
        assert recorder.messages.count("upload_file_stuck_cleared") == 1
    finally:
        held.set()
        logger.removeHandler(recorder)
        logger.setLevel(level)
