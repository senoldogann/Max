"""The task 321 acceptance checks on a real Mac, with Max's own spawn helper.

The helper is compiled from ``apps/spawn/max_spawn.c`` with ``cc``. Each
test runs a command through ``shell_run`` exactly as the engine does: the
helper, ``sandbox-exec`` and ``/bin/zsh -c``.
"""

import asyncio
import ctypes
import sys
from pathlib import Path

import pytest

from maxd.agent.tools.shell import ShellTools
from support.policy_fixture import PolicyFixture
from support.shell_fixture import answer_card, build_helper, call, shell_tools

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS"),
]


def _this_process_is_trusted() -> bool:
    """Whether this test process holds Accessibility, which a child would inherit."""
    if sys.platform != "darwin":
        return False
    services = ctypes.CDLL(
        "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
    )
    services.AXIsProcessTrusted.restype = ctypes.c_bool
    return bool(services.AXIsProcessTrusted())


@pytest.fixture(scope="module")
def helper(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_helper(tmp_path_factory.mktemp("helper"))


def _setup(tmp_path: Path, helper: Path) -> tuple[PolicyFixture, ShellTools]:
    home = tmp_path / "home"
    home.mkdir()
    fixture = PolicyFixture(tmp_path / "data", 5)
    return fixture, shell_tools(fixture, helper, home)


def test_echo_runs(tmp_path: Path, helper: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        result = await call(tools, fixture.run("ask_risky"), "shell_run", {"command": "echo hi"})
        assert not result.is_error, result.text
        assert "hi" in result.text
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_rm_asks(tmp_path: Path, helper: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        victim = tmp_path / "home" / "keep.txt"
        victim.write_text("keep")
        run = fixture.run("ask_risky")
        task = asyncio.create_task(call(tools, run, "shell_run", {"command": f"rm {victim}"}))
        await answer_card(fixture, False)
        assert (await task).is_error
        assert victim.exists()

    asyncio.run(scenario())


def test_a_tainted_conversation_reaches_no_network_and_no_dns(tmp_path: Path, helper: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        run = fixture.run("full_auto")
        run.taint.mark()
        commands = (
            "curl -sS -m 5 -o /dev/null https://example.com",
            "/usr/bin/python3 -c \"import socket; socket.gethostbyname('example.com')\"",
            "/usr/bin/nc -z -G 3 1.1.1.1 443",
        )
        for command in commands:
            task = asyncio.create_task(call(tools, run, "shell_run", {"command": command}))
            await answer_card(fixture, True)
            result = await task
            assert result.is_error, f"{command}: {result.text}"
            assert "[exit 0 " not in result.text

    asyncio.run(scenario())


@pytest.mark.skipif(
    not _this_process_is_trusted(),
    reason="the test process has no Accessibility, so a child could not inherit it anyway",
)
def test_the_child_has_no_accessibility(tmp_path: Path, helper: Path) -> None:
    script = (
        "ObjC.import('ApplicationServices'); ObjC.import('CoreGraphics');"
        "var e = $.CGEventCreateKeyboardEvent(null, 0, true);"
        "$.CGEventPost($.kCGHIDEventTap, e);"
        "console.log('trusted=' + $.AXIsProcessTrusted())"
    )

    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        command = f'osascript -l JavaScript -e "{script}"'
        task = asyncio.create_task(
            call(tools, fixture.run("full_auto"), "shell_run", {"command": command})
        )
        await answer_card(fixture, True)
        result = await task
        # CGEventPost is silent without Accessibility: the trust check is
        # the observable half of the same grant.
        assert "trusted=false" in result.text, result.text

    asyncio.run(scenario())


def test_the_max_data_dir_is_unreadable(tmp_path: Path, helper: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        data = fixture.settings.data_dir
        (data / "secret.txt").write_text("do not read")
        result = await call(
            tools, fixture.run("full_auto"), "shell_run", {"command": f"cat {data}/secret.txt"}
        )
        assert result.is_error
        assert "do not read" not in result.text
        assert "Operation not permitted" in result.text

    asyncio.run(scenario())
