"""The task 321 acceptance checks on a real Mac, with Max's own spawn helper.

The helper is compiled from ``apps/spawn/max_spawn.c`` with ``cc``. Each
test runs a command through ``shell_run`` exactly as the engine does: the
helper, ``sandbox-exec`` and ``/bin/zsh -c``.
"""

import asyncio
import contextlib
import ctypes
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from maxd.agent.tools.registry import JsonObject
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


def _alive(pattern: str) -> bool:
    """Whether a process whose command line matches ``pattern`` still runs."""
    found = subprocess.run(["/usr/bin/pgrep", "-f", pattern], capture_output=True, check=False)
    return found.returncode == 0


async def _gone(pattern: str) -> bool:
    """Whether every process matching ``pattern`` is gone within the stop grace."""
    for _ in range(60):
        if not _alive(pattern):
            return True
        await asyncio.sleep(0.05)
    return False


def test_review_a_background_child_dies_with_the_run(tmp_path: Path, helper: Path) -> None:
    """Review finding 3: the exact line the review ran outlived the run."""

    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        command = "sleep 4243 >/dev/null 2>&1 & echo started"
        result = await call(tools, fixture.run("full_auto"), "shell_run", {"command": command})
        assert "started" in result.text, result.text
        assert await _gone("sleep 4243")

    asyncio.run(scenario())


def test_a_background_child_holding_the_output_does_not_hold_the_run(
    tmp_path: Path, helper: Path
) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        arguments: JsonObject = {"command": "sleep 4244 & echo started", "timeout_s": 60}
        started = time.monotonic()
        result = await call(tools, fixture.run("full_auto"), "shell_run", arguments)
        assert time.monotonic() - started < 10
        assert result.text.startswith("[exit 0 in "), result.text
        assert await _gone("sleep 4244")

    asyncio.run(scenario())


def test_a_timeout_stops_a_child_that_ignores_sigterm(tmp_path: Path, helper: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        command = "(trap '' TERM; sleep 4245) >/dev/null 2>&1 & trap '' TERM; sleep 60"
        arguments: JsonObject = {"command": command, "timeout_s": 1}
        result = await call(tools, fixture.run("full_auto"), "shell_run", arguments)
        assert "timed out after 1s" in result.text, result.text
        assert await _gone("sleep 4245")

    asyncio.run(scenario())


def test_shell_kill_stops_the_job_and_its_children(tmp_path: Path, helper: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        command = "sleep 4246 >/dev/null 2>&1 & echo started; sleep 60"
        arguments: JsonObject = {"command": command, "background": True, "timeout_s": 120}
        started = await call(tools, fixture.run("full_auto"), "shell_run", arguments)
        job = re.search(r"job ([0-9a-f]{16})", started.text)
        assert job is not None, started.text
        await asyncio.sleep(0.3)
        assert _alive("sleep 4246")
        killed = await call(tools, fixture.run("full_auto"), "shell_kill", {"job_id": job[1]})
        assert killed.text.startswith("[killed after "), killed.text
        assert await _gone("sleep 4246")
        await tools.close()

    asyncio.run(scenario())


def test_stopping_the_run_stops_the_command_and_its_children(tmp_path: Path, helper: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        command = "sleep 4247 >/dev/null 2>&1 & sleep 60"
        arguments: JsonObject = {"command": command, "timeout_s": 90}
        task = asyncio.create_task(call(tools, fixture.run("full_auto"), "shell_run", arguments))
        await asyncio.sleep(0.5)
        assert _alive("sleep 4247")
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        assert await _gone("sleep 4247")
        assert await _gone("sleep 60 ")

    asyncio.run(scenario())


def test_maxd_exiting_stops_the_command_and_its_children(tmp_path: Path, helper: Path) -> None:
    """A stand-in maxd starts the helper as maxd does, then dies at once."""
    stand_in = (
        "import os, subprocess, sys, time\n"
        "subprocess.Popen([sys.argv[1], '/bin/zsh', '-c', "
        "'sleep 4248 >/dev/null 2>&1 & sleep 4249'], start_new_session=True,"
        " stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "time.sleep(0.5)\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", stand_in, str(helper)], check=True, timeout=30)

    async def scenario() -> None:
        assert await _gone("sleep 4248")
        assert await _gone("sleep 4249")

    asyncio.run(scenario())


def test_review_a_command_cannot_signal_or_read_other_processes(
    tmp_path: Path, helper: Path
) -> None:
    """Review finding 7: maxd and the CLI are outside the command's reach."""
    other = subprocess.Popen(
        ["/bin/sleep", "4250"],
        env={**os.environ, "REVIEW_SECRET": "token-from-the-cli"},
        start_new_session=True,
    )

    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)

        async def untainted(command: str) -> str:
            # A fresh chat each time: every result taints the one it enters.
            return (
                await call(tools, fixture.run("full_auto"), "shell_run", {"command": command})
            ).text

        killed = await untainted(f"kill {other.pid}")
        assert "not permitted" in killed, killed
        assert other.poll() is None
        listed = await untainted(f"ps -wwE -p {other.pid}")
        assert "token-from-the-cli" not in listed
        own = await untainted("sleep 5 & kill $!; echo own=$?")
        assert "own=0" in own, own

    try:
        asyncio.run(scenario())
    finally:
        other.kill()
        other.wait()


@pytest.mark.xfail(
    strict=True,
    reason="no sandbox rule stops sysctl(KERN_PROCARGS2) on macOS 26 (measured); "
    "see docs/architecture/hands.md",
)
def test_a_command_cannot_read_another_processes_environment(tmp_path: Path, helper: Path) -> None:
    """Pins the known gap: when it starts passing, drop the xfail."""
    other = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        env={**os.environ, "REVIEW_SECRET": "token-from-the-cli"},
        start_new_session=True,
    )
    reader = (
        "import ctypes, sys\n"
        "libc = ctypes.CDLL(None)\n"
        "mib = (ctypes.c_int * 3)(1, 49, int(sys.argv[1]))\n"
        "size = ctypes.c_size_t(1 << 20)\n"
        "buf = ctypes.create_string_buffer(size.value)\n"
        "libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0)\n"
        "print('leaked' if b'token-from-the-cli' in buf.raw[: size.value] else 'hidden')\n"
    )
    script = tmp_path / "home" / "reader.py"

    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, helper)
        script.write_text(reader)
        command = f"{sys.executable} -I {script} {other.pid}"
        result = await call(tools, fixture.run("full_auto"), "shell_run", {"command": command})
        assert "hidden" in result.text, result.text

    try:
        asyncio.run(scenario())
    finally:
        other.kill()
        other.wait()
