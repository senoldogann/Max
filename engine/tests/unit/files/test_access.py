"""File work never hangs on a macOS privacy prompt, and stored calls keep no file text."""

import asyncio
import errno
import json
import threading
from pathlib import Path

import pytest

from maxd.files import access
from maxd.files.access import FileAccessBlocked, grant_for, off_loop
from maxd.providers.base import ToolCall, event_to_dict

_HOME = Path("/Users/owner")


def test_a_read_that_waits_on_a_prompt_times_out_naming_the_grant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(access, "ACCESS_TIMEOUT_SECONDS", 0.05)
    answered = threading.Event()

    def waits_on_the_owner() -> str:
        answered.wait(5)
        return "text"

    async def scenario() -> None:
        with pytest.raises(FileAccessBlocked) as blocked:
            await off_loop(waits_on_the_owner, _HOME / "Desktop" / "a.txt", _HOME)
        assert blocked.value.waiting
        assert "Desktop Folder" in str(blocked.value)
        assert "Privacy & Security" in str(blocked.value)

    try:
        asyncio.run(scenario())
    finally:
        answered.set()


def test_a_refused_grant_is_named_too() -> None:
    def refused() -> str:
        raise PermissionError(errno.EPERM, "Operation not permitted")

    with pytest.raises(FileAccessBlocked) as blocked:
        asyncio.run(off_loop(refused, _HOME / "Documents" / "a.txt", _HOME))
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
