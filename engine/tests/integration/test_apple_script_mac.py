"""``apple_script`` on a real Mac (task 324 acceptance).

osascript computes 2+2 in both languages, and a Notes round trip
creates, reads back and deletes one note. The Notes test skips
without the Automation grant for Notes (error -1743): first use of
each app needs the owner at the Mac once, under MaxAgent, so a CI Mac
without the grant cannot pass it and must not fail it either. Nothing
here may leave a note behind: the delete runs in a ``finally``.
"""

import asyncio
import sys
import uuid

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.apple_script import AppleScriptTools
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.agent.tools.untrusted import ignore_untrusted_content
from support.gates import FullAutoGate

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires macOS"),
]

_RUN = RunContext("apple-mac-test", "full_auto", None, "fixture-chat", ConversationTaint(False))


def _run(arguments: JsonObject) -> ToolResult:
    tools = AppleScriptTools.on_this_mac(FullAutoGate(), ignore_untrusted_content)  # type: ignore[arg-type]
    return asyncio.run(tools.registry().call(_RUN, "apple_script", arguments))


def test_osascript_returns_two_plus_two() -> None:
    applescript = _run({"script": "return 2 + 2"})
    assert not applescript.is_error, applescript.text
    assert "4" in applescript.text
    jxa = _run({"script": "2 + 2", "language": "JavaScript"})
    assert not jxa.is_error, jxa.text
    assert "4" in jxa.text


@pytest.mark.mac_tcc
def test_notes_round_trip() -> None:
    marker = f"max-task324-{uuid.uuid4().hex}"
    created = _run(
        {
            "script": 'tell application "Notes" to make new note '
            f'with properties {{name:"{marker}", body:"{marker}"}}'
        }
    )
    if "-1743" in created.text:
        pytest.skip("no Automation grant for Notes under this process (error -1743)")
    assert not created.is_error, created.text
    try:
        read = _run(
            {
                "script": 'tell application "Notes" to get name of '
                f'first note whose name is "{marker}"'
            }
        )
        assert not read.is_error, read.text
        assert marker in read.text
    finally:
        deleted = _run(
            {"script": f'tell application "Notes" to delete (every note whose name is "{marker}")'}
        )
        assert not deleted.is_error, deleted.text
