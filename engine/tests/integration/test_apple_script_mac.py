"""apple_script through the real osascript on a Mac (task 324).

The arithmetic test needs no grant: a script that drives no app never
asks for Automation. The Notes round trip needs the Notes Automation
grant for the process running the tests. Asking for it would pop a
dialog that holds osascript until someone answers, so the test runs only
when ``MAX_TEST_NOTES_AUTOMATION=1`` says the grant is already there,
and skips when osascript still answers -1743 (not authorized).
"""

import asyncio
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.apple_script import AppleScriptTools
from maxd.desktop.osascript import Osascript
from maxd.store import initialize_database
from maxd.store.conversation_taint import ConversationTaintStore
from support.gates import FullAutoGate

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires macOS osascript"),
]


def _tools(tmp_path: Path) -> AppleScriptTools:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    return AppleScriptTools(FullAutoGate(), Osascript(), ConversationTaintStore(database))


def _run() -> RunContext:
    # Already tainted, so the tool's mark needs no stored run.
    taint = ConversationTaint(True)
    taint.mark_stored()
    return RunContext("apple-script-mac", "full_auto", None, taint)


@pytest.mark.parametrize(
    ("language", "script"), [("AppleScript", "return 2 + 2"), ("JavaScript", "2 + 2")]
)
def test_osascript_returns_two_plus_two(tmp_path: Path, language: str, script: str) -> None:
    result = asyncio.run(_tools(tmp_path).run(_run(), {"script": script, "language": language}))
    assert not result.is_error, result.text
    assert "\n4\n" in result.text


def _alive(marker: str) -> bool:
    found = subprocess.run(
        ["/usr/bin/pgrep", "-f", marker], capture_output=True, check=False, timeout=5
    )
    return found.returncode == 0


def test_a_timeout_kills_the_whole_process_group() -> None:
    # A background child started through do shell script must die with
    # osascript: the kill goes to the session, not to one pid.
    marker = f"{100 + uuid.uuid4().int % 900}.{uuid.uuid4().int % 10**6:06d}"
    script = f'do shell script "/bin/sleep {marker} > /dev/null 2>&1 &"\ndelay 60'
    started = time.monotonic()
    outcome = asyncio.run(Osascript().run("AppleScript", script, 1.0))
    elapsed = time.monotonic() - started
    assert outcome.returncode is None
    assert elapsed < 5.0
    deadline = time.monotonic() + 2.0
    while _alive(marker) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _alive(marker)


@pytest.mark.skipif(
    os.environ.get("MAX_TEST_NOTES_AUTOMATION") != "1",
    reason="requires the Notes Automation grant; set MAX_TEST_NOTES_AUTOMATION=1 once granted",
)
def test_a_note_round_trip(tmp_path: Path) -> None:
    tools = _tools(tmp_path)
    marker = f"max-apple-script-{uuid.uuid4().hex[:8]}"
    script = (
        'tell application "Notes"\n'
        f'\tset made to make new note with properties {{name:"{marker}", body:"{marker} body"}}\n'
        "\tset found to plaintext of made\n"
        "\tdelete made\n"
        "\treturn found\n"
        "end tell"
    )
    result = asyncio.run(tools.run(_run(), {"script": script, "language": "AppleScript"}))
    if result.is_error and "-1743" in result.text:
        pytest.skip("no Notes Automation grant for this process")
    assert not result.is_error, result.text
    assert f"{marker} body" in result.text
