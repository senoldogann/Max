"""File work never hangs on a macOS privacy prompt, and stored calls keep no file text."""

import asyncio
import errno
import json
import threading
from pathlib import Path

import pytest

from maxd.files.access import FileAccess, FileAccessBlocked, grant_for
from maxd.files.guard import CallCancelled, CallGuard
from maxd.providers.base import ToolCall
from maxd.providers.events import event_to_dict

_HOME = Path("/Users/owner")


def test_a_read_that_waits_on_a_prompt_times_out_naming_the_grant() -> None:
    answered = threading.Event()

    def waits_on_the_owner(_: CallGuard) -> str:
        answered.wait(5)
        return "text"

    async def scenario() -> None:
        with pytest.raises(FileAccessBlocked) as blocked:
            await FileAccess(1, 0.05, _HOME).run(waits_on_the_owner, _HOME / "Desktop" / "a.txt")
        assert blocked.value.waiting and not blocked.value.started
        assert "Desktop Folder" in str(blocked.value)
        assert "Privacy & Security" in str(blocked.value)

    try:
        asyncio.run(scenario())
    finally:
        answered.set()


def test_a_refused_grant_is_named_too() -> None:
    def refused(_: CallGuard) -> str:
        raise PermissionError(errno.EPERM, "Operation not permitted")

    with pytest.raises(FileAccessBlocked) as blocked:
        asyncio.run(FileAccess(1, 5, _HOME).run(refused, _HOME / "Documents" / "a.txt"))
    assert not blocked.value.waiting and "Documents Folder" in str(blocked.value)


def test_grants_follow_the_folder() -> None:
    assert grant_for(_HOME / "Downloads" / "x", _HOME) == "Downloads Folder"
    assert grant_for(Path("/Volumes/USB/x"), _HOME) == "Removable Volumes"
    assert grant_for(_HOME / "Library" / "Mail" / "x", _HOME) == "Full Disk Access"


def test_a_stored_file_write_holds_the_path_and_a_length() -> None:
    call = ToolCall("c1", "file_write", json.dumps({"path": "a.md", "content": "private text"}))
    stored = event_to_dict(call)
    raw = stored["arguments_json"]
    assert isinstance(raw, str)
    assert "private text" not in raw
    assert json.loads(raw) == {"path": "a.md", "content_length": 12}


def test_a_timed_out_call_cancels_every_later_step() -> None:
    """The guard is cancelled at the timeout: a step after it raises and is never taken."""
    answered = threading.Event()
    steps: list[str] = []
    finished = threading.Event()

    def change(guard: CallGuard) -> None:
        answered.wait(5)
        try:
            guard.commit()
            steps.append("replaced")
        except CallCancelled:
            steps.append("stopped")
        finished.set()

    async def scenario() -> None:
        with pytest.raises(FileAccessBlocked) as blocked:
            await FileAccess(1, 0.05, _HOME).run(change, _HOME / "Desktop" / "a.txt")
        assert not blocked.value.started

    try:
        asyncio.run(scenario())
    finally:
        answered.set()
    assert finished.wait(5) and steps == ["stopped"]


def test_a_guard_reports_a_change_that_had_begun() -> None:
    guard = CallGuard()
    guard.check()
    guard.commit()
    assert guard.cancel()
    with pytest.raises(CallCancelled):
        guard.check()
