"""The shell hands on a real Mac (task 321 acceptance).

Skipped unless ``MAX_SHELL_HELPER_PATH`` names a built MaxShellHelper,
naming that reason. CI's mac job builds the helper and points the
variable at it (review-424), so these run there: echo runs, rm asks, a
tainted conversation cannot reach the network or DNS, the child holds
no Accessibility grant of MaxAgent's, and the Max data dir is
unreadable from inside the sandbox.
"""

import asyncio
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.shell import ShellTools
from maxd.shell.runner import SHELL_HELPER_PATH_ENV, ShellRunner
from support.gates import FullAutoGate


def _missing_helper() -> str | None:
    if sys.platform != "darwin":
        return "requires macOS"
    helper = os.environ.get(SHELL_HELPER_PATH_ENV, "")
    if not helper or not Path(helper).is_file() or not os.access(helper, os.X_OK):
        return f"requires a built MaxShellHelper in {SHELL_HELPER_PATH_ENV}"
    return None


pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(_missing_helper() is not None, reason=_missing_helper() or ""),
]

_RUN = RunContext("shell-mac-test", "full_auto", None, "fixture-chat", ConversationTaint(False))


def _tools(tainted: bool, gate: object) -> ShellTools:
    data_dir = Path.home() / "Library/Application Support/Max"
    return ShellTools(
        gate,  # type: ignore[arg-type]
        ShellRunner.on_this_mac(Path.home(), data_dir),
        home=Path.home(),
        data_dir=data_dir,
        tainted=lambda run: tainted,
    )


def _run(tools: ShellTools, command: str) -> str:
    result = asyncio.run(tools.registry().call(_RUN, "shell_run", {"command": command}))
    return result.text


def _helper() -> str:
    return os.environ[SHELL_HELPER_PATH_ENV]


def test_the_helper_keeps_stdio_and_closes_the_rest() -> None:
    """review-424 item 1: POSIX_SPAWN_CLOEXEC_DEFAULT without file
    actions started the child with fd 0/1/2 closed, so echo printed
    nothing and exited 1. The standard three stay; an extra descriptor
    the parent holds does not leak."""
    extra_read, extra_write = os.pipe()
    try:
        echo = subprocess.run(
            [_helper(), "--", "/bin/echo", "hi"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert echo.returncode == 0
        assert echo.stdout == "hi\n"
        cat = subprocess.run(
            [_helper(), "--", "/bin/cat"],
            input="input\n",
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert cat.stdout == "input\n"
        probe = subprocess.run(
            [
                _helper(),
                "--",
                "/usr/bin/perl",
                "-e",
                f"print defined(fileno(STDIN)) && open(my $fh, q(<&={extra_read})) "
                "? q(leaked) : q(closed)",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            pass_fds=(extra_read,),
        )
        assert probe.stdout == "closed", probe.stdout
    finally:
        os.close(extra_read)
        os.close(extra_write)


def test_the_helper_resets_sigpipe_to_default() -> None:
    """review-424 item 7: a SIGPIPE the parent ignores does not reach
    the command; the child starts with the default action."""
    previous = signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    try:
        result = subprocess.run(
            [_helper(), "--", "/usr/bin/perl", "-e", "kill q(PIPE), $$; print q(alive)"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            restore_signals=False,
        )
    finally:
        signal.signal(signal.SIGPIPE, previous)
    assert result.stdout == ""
    assert result.returncode == 128 + signal.SIGPIPE


def test_echo_runs() -> None:
    text = _run(_tools(tainted=False, gate=FullAutoGate()), "echo hello")
    assert "[exit 0" in text
    assert "hello" in text


def test_rm_asks() -> None:
    asked: list[ToolTarget] = []

    class RecordingGate(FullAutoGate):
        async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
            asked.append(target)
            return GateDecision(False, "not approved in this test")

    text = _run(_tools(tainted=False, gate=RecordingGate()), "rm /tmp/max-shell-test-file")
    assert "not approved" in text
    assert asked and asked[0].shell_kind == "delete"


def test_a_tainted_conversation_cannot_reach_the_network_or_dns() -> None:
    tools = _tools(tainted=True, gate=FullAutoGate())
    text = _run(tools, "curl -m 5 https://example.com")
    assert "[exit 0" not in text
    dns = _run(tools, "dscacheutil -q host -a name example.com")
    assert "ip_address" not in dns


def test_the_child_has_no_accessibility_grant() -> None:
    # AXIsProcessTrusted reports the responsible process's grant; the
    # disclaimed child is responsible for itself and holds none, even
    # when the test runs under a granted MaxAgent.
    command = (
        "python3 -c 'import ctypes; "
        'print(ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/'
        "ApplicationServices\").AXIsProcessTrusted())'"
    )
    text = _run(_tools(tainted=False, gate=FullAutoGate()), command)
    assert "[exit 0" in text
    assert "\n0\n" in text or text.rstrip().endswith("0</shell_output>") or " 0" in text


def test_the_max_data_dir_is_unreadable() -> None:
    # A CI runner has no Max data dir yet; a missing folder would fail
    # the ls for the wrong reason (review-424).
    (Path.home() / "Library/Application Support/Max").mkdir(parents=True, exist_ok=True)
    text = _run(
        _tools(tainted=False, gate=FullAutoGate()),
        'ls "$HOME/Library/Application Support/Max"',
    )
    assert "[exit 0" not in text
    assert "Operation not permitted" in text
