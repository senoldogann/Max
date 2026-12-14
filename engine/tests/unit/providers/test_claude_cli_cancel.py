"""Unit test: cancelling a claude-subscription run kills the CLI child.

A tiny script stands in for ``claude``: it records its pid, reads the
prompt from stdin, then sleeps. Cancelling the provider stream must end
the task with ``CancelledError`` and leave no child behind: the
provider's ``finally`` kills the process it started.
"""

import asyncio
import os
from pathlib import Path

import pytest

from maxd.agent.prompt import base_system_prompt
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, ProviderEvent
from maxd.providers.claude_cli import ClaudeSubscriptionProvider

_FAKE_CLAUDE = '''#!/usr/bin/env python3
"""Stand-in for the claude CLI: record the pid, then sleep until killed."""

import os
import sys
import time
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    print("2.1.337 (Claude Code)")
    sys.exit(0)
Path(sys.argv[0]).with_name("fake-claude.pid").write_text(str(os.getpid()))
sys.stdin.read()
time.sleep(60)
'''


async def _collect(provider: ClaudeSubscriptionProvider) -> list[ProviderEvent]:
    return [
        event
        async for event in provider.stream(
            [ChatMessage(role="user", text="hi")],
            base_system_prompt("claude-subscription"),
            None,
            CLI_DEFAULT,
        )
    ]


def test_cancel_kills_the_child_process(tmp_path: Path) -> None:
    script = tmp_path / "fake-claude.py"
    script.write_text(_FAKE_CLAUDE, encoding="utf-8")
    script.chmod(0o755)
    pid_file = tmp_path / "fake-claude.pid"
    provider = ClaudeSubscriptionProvider(executable=script, cwd=tmp_path)

    async def cancel_mid_stream() -> None:
        task = asyncio.create_task(_collect(provider), name="fake-claude-run")
        deadline = asyncio.get_running_loop().time() + 5
        while not pid_file.exists():
            if asyncio.get_running_loop().time() > deadline:
                task.cancel()
                raise AssertionError("the fake claude child never started")
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_mid_stream())
    pid = int(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
