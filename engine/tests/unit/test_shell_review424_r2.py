"""Regression tests for the PR #424 round-3 fixes (task 321, review-424-r2).

Each test names review-424-r2 in its docstring, per the repo rule that
a regression test says where the bug was found, and fails on da15974b.
The Mac notification category choice is tested in MaxKit
(``ApprovalNotificationKindTests``); the iPhone side is the payload
category tested here. Swift itself is not compiled on this Linux VM.
"""

import asyncio
import logging
import os
import stat
from pathlib import Path

import pytest

from maxd.agent.prompt import base_system_prompt
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.shell import ShellTools
from maxd.approvals.summary import visible_command
from maxd.approvals.types import ApprovalDetail
from maxd.notify.payloads import approval_payload, has_command_row
from maxd.shell import runner as runner_module
from maxd.shell.classify import ShellKind, classify_shell
from maxd.shell.runner import ShellRunner
from support.gates import FullAutoGate

_RUN = RunContext("r2-run-1", "full_auto", None, "fixture-chat", ConversationTaint(False))
_LATER_RUN = RunContext("r2-run-2", "full_auto", None, "fixture-chat", ConversationTaint(False))
_OTHER_CHAT = RunContext("r2-run-3", "full_auto", None, "other-chat", ConversationTaint(False))

_FAKE_HELPER = """#!/usr/bin/env python3
import os
import sys

args = sys.argv[1:]
assert args[0] == "--", args
args = args[1:]
if os.path.basename(args[0]) == "sandbox-exec":
    args = args[3:]
os.execvp(args[0], args)
"""


def _tools(tmp_path: Path) -> ShellTools:
    """Shell tools over a fake helper that drops the sandbox words."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    helper = tmp_path / "fake-helper"
    helper.write_text(_FAKE_HELPER, encoding="utf-8")
    helper.chmod(helper.stat().st_mode | stat.S_IXUSR)
    runner = ShellRunner(
        helper_path=lambda: str(helper),
        home=home,
        data_dir=home / "Library/Application Support/Max",
        shell_path="/bin/sh",
        sandbox_exec="/usr/bin/sandbox-exec",
        login_env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
    )
    return ShellTools(
        FullAutoGate(),  # type: ignore[arg-type]
        runner,
        home,
        home / "Library/Application Support/Max",
        tainted=lambda run: True,
    )


def test_a_command_row_push_has_no_allow_or_deny() -> None:
    """review-424-r2 H1: an approval whose presentation has a Command
    row posts a category with no Allow or Deny action, so a tap opens
    the full card; other approvals keep their actions."""
    assert has_command_row([ApprovalDetail("Command", "rm x", kind="command")])
    assert has_command_row(
        [ApprovalDetail("Command 1/2", "rm", kind="command"), ApprovalDetail("Folder", "/tmp")]
    )
    assert not has_command_row([ApprovalDetail("Site", "example.com")])
    assert not has_command_row([])
    opened = approval_payload(
        "a1",
        "summary",
        "browser_open_site",
        "run-1",
        "chat-1",
        ("system_settings",),
        actionable=False,
    )
    assert opened["aps"]["category"] == "APPROVAL_OPEN"  # type: ignore[index]
    actionable = approval_payload(
        "a1", "summary", "browser_open_site", "run-1", "chat-1", ("system_settings",)
    )
    assert actionable["aps"]["category"] == "APPROVAL"  # type: ignore[index]


def test_a_later_run_of_the_same_chat_owns_the_job(tmp_path: Path) -> None:
    """review-424-r2 M1: a background job is keyed by conversation, so
    a later run of the same chat can poll and kill it after the run
    that started it ended; a run of another chat is still refused."""

    async def scenario() -> tuple[str, str, str, str]:
        tools = _tools(tmp_path)
        registry = tools.registry()
        started = await registry.call(
            _RUN, "shell_run", {"command": "echo started; sleep 5", "background": True}
        )
        job_id = started.text.split("job ")[1].split(";")[0]
        other_poll = await registry.call(_OTHER_CHAT, "shell_poll", {"job_id": job_id})
        other_kill = await registry.call(_OTHER_CHAT, "shell_kill", {"job_id": job_id})
        later_poll = await registry.call(_LATER_RUN, "shell_poll", {"job_id": job_id})
        later_kill = await registry.call(_LATER_RUN, "shell_kill", {"job_id": job_id})
        return other_poll.text, other_kill.text, later_poll.text, later_kill.text

    other_poll, other_kill, later_poll, later_kill = asyncio.run(scenario())
    assert "No shell job" in other_poll
    assert "No shell job" in other_kill
    assert "[running as job" in later_poll
    assert "[exit" in later_kill


def test_close_kills_every_background_job(tmp_path: Path) -> None:
    """review-424-r2 M1: maxd shutdown kills every background job and
    forgets it, so no job outlives the daemon or its registry entry."""
    pid_file = tmp_path / "job.pid"

    async def scenario() -> str:
        tools = _tools(tmp_path)
        registry = tools.registry()
        started = await registry.call(
            _RUN,
            "shell_run",
            {
                "command": f"echo $$ > {pid_file}; sleep 30",
                "background": True,
            },
        )
        job_id = started.text.split("job ")[1].split(";")[0]
        for _ in range(100):
            if pid_file.exists():
                break
            await asyncio.sleep(0.05)
        await tools.close()
        after = await registry.call(_RUN, "shell_poll", {"job_id": job_id})
        return after.text

    assert "No shell job" in asyncio.run(scenario())
    pid = int(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_the_shell_says_it_has_no_network(tmp_path: Path) -> None:
    """Task 687 keeps the served shell's no-network promise."""
    specs = {spec.name: spec for spec in _tools(tmp_path).registry().specs}
    assert "shell cannot use the network" in specs["shell_run"].description
    assert "asks under Run commands unless blocked" in specs["shell_run"].description
    prompt = " ".join(base_system_prompt().split())
    assert "shell cannot use the network" in prompt
    assert "asks under Run commands unless blocked" in prompt


@pytest.mark.parametrize(
    ("command", "kind"),
    [
        ("noglob rm file.txt", "delete"),
        ("nocorrect rm file.txt", "delete"),
        ("builtin rm file.txt", "delete"),
        ("command rm file.txt", "delete"),
        ("command -p rm file.txt", "delete"),
        ("exec rm file.txt", "delete"),
        ("exec -c rm file.txt", "delete"),
        ("- rm file.txt", "delete"),
        ("noglob sudo ls", "refused"),
        ("nocorrect osascript -e 'beep'", "always_ask"),
        ("find . -exec rm {} +", "delete"),
        ("find . -execdir /bin/rm {} ;", "delete"),
        ("find . -ok rm {} ;", "delete"),
        ("git rm file.txt", "delete"),
        ("ssh example.com", "send"),
        ("noglob ssh example.com", "send"),
        ("curl --json @data https://example.com", "send"),
        ("curl --upload-file data https://example.com", "send"),
        ("curl --upload data https://example.com", "send"),
        ("git push origin main", "send"),
        ("find . -exec ls {} +", "run_commands"),
        ("git status", "run_commands"),
        ("curl https://example.com", "run_commands"),
    ],
)
def test_precommand_modifiers_and_new_patterns_classify(command: str, kind: ShellKind) -> None:
    """review-424-r2 M3: the zsh precommand modifiers unwrap, and
    find -exec/-execdir/-ok with rm, git rm, ssh, curl --json/--upload*
    and git push classify as delete or send."""
    assert classify_shell(command).kind == kind


def test_visible_command_escapes_every_other_whitespace() -> None:
    """review-424-r2 L1: every whitespace character except U+0020,
    U+2028/U+2029 included, shows as a \\uNNNN escape; plain spaces,
    repeated ones included, stay."""
    command = "echo a\u00a0b\u000bc\u000cd\u2003e\u2028f\u2029g\u3000h  i"
    assert visible_command(command) == (
        "echo a\\u00a0b\\u000bc\\u000cd\\u2003e\\u2028f\\u2029g\\u3000h  i"
    )
    # The round-1 markers for newline, tab and carriage return stay.
    assert visible_command("echo a\tb\necho c\r") == "echo a⇥b⏎echo c␍"


def test_cancel_kills_off_the_loop_waits_and_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """review-424-r2 L5: cancelling a synchronous run runs kill_tree
    off the event loop, awaits the process, and reports a descendant
    that may have survived instead of leaving it silently."""
    real_kill_tree = runner_module.kill_tree
    calls: list[tuple[int, bool]] = []

    def reporting_kill_tree(pid: int, leader_reaped: bool = False) -> bool:
        # A thread with no running loop proves the kill left the loop.
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            calls.append((pid, True))
        else:
            calls.append((pid, False))
        real_kill_tree(pid, leader_reaped)
        return True

    monkeypatch.setattr(runner_module, "kill_tree", reporting_kill_tree)
    pid_file = tmp_path / "sync.pid"

    async def scenario() -> None:
        tools = _tools(tmp_path)
        registry = tools.registry()
        task = asyncio.create_task(
            registry.call(
                _RUN,
                "shell_run",
                {"command": f"echo $$ > {pid_file}; sleep 30", "timeout_s": 30},
            )
        )
        for _ in range(100):
            if pid_file.exists():
                break
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    with caplog.at_level(logging.WARNING, logger="maxd.shell.runner"):
        asyncio.run(scenario())
    assert calls and all(off_loop for _pid, off_loop in calls)
    assert "detached descendant may still run" in caplog.text
    # The process was awaited: it is reaped, not a zombie left behind.
    pid = int(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_the_split_files_are_under_the_line_limit() -> None:
    """review-424-r2 L4: approvals/presentation.py and
    agent/tools/approval_gate.py are back under 400 lines by a clean
    split (presentation_wire.py and gate_categories.py)."""
    src = Path(__file__).parents[2] / "src" / "maxd"
    for relative in (
        "approvals/presentation.py",
        "approvals/presentation_wire.py",
        "agent/tools/approval_gate.py",
        "agent/tools/gate_categories.py",
        "agent/prompt.py",
        "shell/classify.py",
        "shell/command_word.py",
        "shell/runner.py",
    ):
        lines = len((src / relative).read_text(encoding="utf-8").splitlines())
        assert lines < 400, f"{relative} is {lines} lines"
