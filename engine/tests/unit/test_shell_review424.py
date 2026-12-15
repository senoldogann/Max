"""Regression tests for the PR #424 review fixes (task 321, review-424).

Each test names review-424 in its docstring, per the repo rule that a
regression test says where the bug was found. The C helper's stdio and
SIGPIPE behaviour is covered by the mac integration tests, which CI now
runs against a helper it builds itself.
"""

import asyncio
import os
import stat
import time
from pathlib import Path
from time import monotonic

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject
from maxd.agent.tools.shell import ShellTools
from maxd.approvals.presentation import (
    approval_presentation,
    presentation_from_json,
    presentation_json,
)
from maxd.approvals.summary import approval_summary, target_details
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopService
from maxd.main import tool_registry
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.settings import Settings
from maxd.shell.classify import classify_shell
from maxd.shell.runner import ShellRunner, ssh_private_keys
from maxd.shell.sandbox import sandbox_profile, sealed_paths
from support.gates import FullAutoGate

_RUN = RunContext("review424-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
_OTHER_RUN = RunContext(
    "review424-other-run", "full_auto", None, "other-chat", ConversationTaint(False)
)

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


def _tools(tmp_path: Path, gate: object) -> ShellTools:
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
        gate,  # type: ignore[arg-type]
        runner,
        home,
        home / "Library/Application Support/Max",
        tainted=lambda run: True,
    )


def _call(tools: ShellTools, run: RunContext, name: str, arguments: JsonObject) -> tuple[str, bool]:
    result = asyncio.run(tools.registry().call(run, name, arguments))
    return result.text, result.is_error


@pytest.mark.parametrize(
    "command",
    [
        "sort -o out in",
        "sort --output=out in",
        "sort --files0-from=list",
        "sort *",
        "sort *.txt",
        "tree -o out",
        "tree -oout",
        "cat *",
        "ls ?",
        "grep pattern [a-z]*.txt",
    ],
)
def test_writers_and_globs_are_not_safe(command: str) -> None:
    """review-424 item 6: sort -o/glob and tree -o are not safe.

    A glob can expand to a file named like an option (``-o``), so no
    globbed command is safe either.
    """
    assert classify_shell(command).kind != "safe"


def test_the_card_shows_newlines_and_tabs_visibly() -> None:
    """review-424 item 4: card text equals the command.

    Newlines and tabs show as visible markers instead of collapsing
    into spaces, and repeated spaces survive.
    """
    command = "echo a\tb\necho  c\r\necho d"
    target = ToolTarget(
        "", "shell_run", command=command, cwd="/Users/owner", shell_kinds=frozenset({"delete"})
    )
    presentation = approval_presentation("shell_run", "delete", target)
    shown = "".join(detail.value for detail in presentation.details if "Command" in detail.label)
    assert shown == "echo a⇥b⏎echo  c␍⏎echo d"


def test_the_card_never_truncates_a_long_command() -> None:
    """review-424 item 4: the whole command reaches the card, uncut,
    and survives the stored-presentation round trip."""
    command = ("echo " + "x" * 90 + "\n") * 20  # 1920 chars, under the tool cap
    target = ToolTarget(
        "", "shell_run", command=command, cwd="/Users/owner", shell_kinds=frozenset({"delete"})
    )
    presentation = approval_presentation("shell_run", "delete", target)
    shown = "".join(detail.value for detail in presentation.details if "Command" in detail.label)
    assert shown == command.replace("\n", "⏎")
    stored = presentation_from_json(presentation_json(presentation))
    assert stored is not None
    reshown = "".join(detail.value for detail in stored.details if "Command" in detail.label)
    assert reshown == shown


def test_the_audit_row_stores_the_full_command() -> None:
    """review-424 item 4: the audit row holds the full command, not a
    280-character excerpt, and the summary shows it visibly."""
    command = "rm " + "y" * 600 + "\nrm other"
    target = ToolTarget(
        "", "shell_run", command=command, cwd="/Users/owner", shell_kinds=frozenset({"delete"})
    )
    details = target_details(target)
    assert details["command"] == command
    summary = approval_summary("delete", details)
    assert "y" * 600 in summary
    assert "⏎" in summary


def test_the_profile_seals_the_credential_stores() -> None:
    """review-424 item 5: ~/.aws, ~/.netrc, ~/.npmrc, ~/.config/gh,
    ~/.gnupg and the keychains directory are sealed like ~/.ssh."""
    home = Path("/Users/owner")
    data = home / "Library/Application Support/Max"
    profile = sandbox_profile(home, data, (), tainted=False)
    for sealed in (
        home / ".aws",
        home / ".netrc",
        home / ".npmrc",
        home / ".config/gh",
        home / ".gnupg",
        home / "Library/Keychains",
    ):
        assert f'(subpath "{sealed}")' in profile, sealed


def test_sealed_paths_resolve_symlinks(tmp_path: Path) -> None:
    """review-424 item 5: a sealed path that is a symlink seals its
    resolved target too, so the check cannot be dodged by a link."""
    home = tmp_path / "home"
    home.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / ".aws").symlink_to(elsewhere, target_is_directory=True)
    sealed = sealed_paths(home, home / "Max")
    assert elsewhere.resolve() in sealed
    assert home / ".aws" in sealed


def test_ssh_keys_cover_subdirectories_and_symlinks(tmp_path: Path) -> None:
    """review-424 item 5: private keys in ~/.ssh subdirectories and
    keys reached through a symlink are sealed; public keys and the
    config stay open."""
    home = tmp_path / "home"
    ssh = home / ".ssh"
    (ssh / "work").mkdir(parents=True)
    (ssh / "work" / "id_work").write_text("key", encoding="utf-8")
    (ssh / "work" / "id_work.pub").write_text("pub", encoding="utf-8")
    (ssh / "config").write_text("host", encoding="utf-8")
    outside = tmp_path / "outside_key"
    outside.write_text("key", encoding="utf-8")
    (ssh / "id_link").symlink_to(outside)
    keys = ssh_private_keys(home)
    assert (ssh / "work" / "id_work").resolve() in keys
    assert outside.resolve() in keys
    assert not any(key.name.endswith(".pub") or key.name == "config" for key in keys)


def test_every_command_is_tainted_until_taint_lands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-424 item 3: with no real taint signal yet, the served
    shell tools treat every run as tainted, so every command asks in
    every mode, safe ones and Full Auto included."""
    helper = tmp_path / "fake-helper"
    helper.write_text(_FAKE_HELPER, encoding="utf-8")
    helper.chmod(helper.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("MAX_SHELL_HELPER_PATH", str(helper))
    asked: list[ToolTarget] = []

    class RecordingGate(FullAutoGate):
        async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
            asked.append(target)
            return GateDecision(False, "not approved in this test")

    settings = Settings(data_dir=tmp_path)
    gate = RecordingGate()
    browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
    memory = MemoryTools(
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR),
        gate,
        tmp_path,
        settings.database_path,
    )
    desktop = DesktopService(MacDriver(settings.data_dir), monotonic)
    registry = tool_registry(settings, browser, desktop, gate, memory)
    # A stored run: shell output taints its chat (task 319), and the
    # registry's taint wrapper withholds a call whose mark cannot land.
    from maxd.store.conversations import ConversationStore
    from maxd.store.runs import RunStore

    chat = ConversationStore(settings.database_path).create_conversation("review424")
    stored = RunStore(settings.database_path).create_run(chat.id)
    run = RunContext(stored.id, "full_auto", None, chat.id, ConversationTaint(False))
    result = asyncio.run(registry.call(run, "shell_run", {"command": "echo hello"}))
    assert result.is_error
    assert asked and asked[0].shell_kind == "safe"
    assert asked[0].tainted is True


def test_a_nul_byte_is_a_clean_tool_error(tmp_path: Path) -> None:
    """review-424 item 10: a NUL byte in the command is refused with a
    clean tool error before the gate, not an escaping ValueError."""

    class ExplodingGate(FullAutoGate):
        async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
            raise AssertionError("the gate must not be asked about a NUL command")

    tools = _tools(tmp_path, ExplodingGate())
    text, is_error = _call(tools, _RUN, "shell_run", {"command": "echo a\x00b"})
    assert is_error
    assert "NUL" in text


def test_only_the_calling_chat_owns_a_background_job(tmp_path: Path) -> None:
    """review-424 item 8, widened by review-424-r2 M1: shell_poll and
    shell_kill accept only job ids the calling chat started."""

    async def scenario() -> tuple[str, str, str, str]:
        tools = _tools(tmp_path, FullAutoGate())
        registry = tools.registry()
        started = await registry.call(
            _RUN, "shell_run", {"command": "echo started; sleep 5", "background": True}
        )
        job_id = started.text.split("job ")[1].split(";")[0]
        other_poll = await registry.call(_OTHER_RUN, "shell_poll", {"job_id": job_id})
        other_kill = await registry.call(_OTHER_RUN, "shell_kill", {"job_id": job_id})
        own_poll = await registry.call(_RUN, "shell_poll", {"job_id": job_id})
        own_kill = await registry.call(_RUN, "shell_kill", {"job_id": job_id})
        return other_poll.text, other_kill.text, own_poll.text, own_kill.text

    other_poll, other_kill, own_poll, own_kill = asyncio.run(scenario())
    assert "No shell job" in other_poll
    assert "No shell job" in other_kill
    assert "[running as job" in own_poll
    assert "[exit" in own_kill


def test_a_timeout_kills_setsid_children(tmp_path: Path) -> None:
    """review-424 item 9: on timeout the whole tree dies, including a
    child that called setsid into its own session and process group."""
    pid_file = tmp_path / "child.pid"
    child = (
        "python3 -c 'import os, time; os.setsid(); "
        f'open("{pid_file}", "w").write(str(os.getpid())); os.close(1); os.close(2); '
        "time.sleep(30)'"
    )
    tools = _tools(tmp_path, FullAutoGate())
    text, is_error = _call(
        tools,
        _RUN,
        "shell_run",
        {"command": f"{child} & sleep 30", "timeout_s": 2},
    )
    assert is_error
    assert "timed out" in text
    # And the result says what the kill cannot prove (review-424).
    assert "orphaned itself may still be running" in text
    child_pid = int(pid_file.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        os.kill(child_pid, 9)
        raise AssertionError(f"setsid child {child_pid} survived the timeout kill")
