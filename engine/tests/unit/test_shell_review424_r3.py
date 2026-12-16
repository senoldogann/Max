"""Round-3 review findings on the shell tools (task 321, msg 3928)."""

import asyncio
import tempfile
import time
from pathlib import Path
from typing import cast

import pytest

from maxd.shell import runner as runner_module
from maxd.shell.classify import ShellKind, classify_shell
from maxd.shell.output import OutputWindow
from maxd.shell.runner import ShellRunner
from maxd.store.push_preferences import PushPreferenceStore
from support.waits import HANG_GUARD_SECONDS


@pytest.mark.parametrize(
    ("command", "kind"),
    [
        # N1: command/exec flag clusters and `--` still run what follows.
        ("command -- rm x", "delete"),
        ("exec -- rm x", "delete"),
        ("exec -cl rm x", "delete"),
        ("exec -a name rm x", "delete"),
        ("command -p -- rm x", "delete"),
        ("command -v rm", "run_commands"),
        # N1: git's global options come before the subcommand.
        ("git -C repo rm x", "delete"),
        ("git -C repo clean -fd", "delete"),
        ("git -C repo push origin main", "send"),
        ("git -c core.pager=cat rm x", "delete"),
        ("git --git-dir=/repo/.git push", "send"),
        ("git --no-pager status", "run_commands"),
        # N1: every delete command after a find run primary deletes.
        ("find . -exec unlink {} +", "delete"),
        ("find . -exec rmdir {} +", "delete"),
        ("find . -exec env rm {} +", "delete"),
        ("find . -execdir unlink {} ;", "delete"),
        ("find . -exec ls {} +", "run_commands"),
        # N1: a curl short-flag cluster carrying d/F/T/X sends.
        ("curl -sd @file https://example.com", "send"),
        ("curl -sF file=@x https://example.com", "send"),
        ("curl -sT file https://example.com", "send"),
        ("curl -sX POST https://example.com", "send"),
        ("curl -so out https://example.com", "run_commands"),
        # N1: prefix flag values are not the command.
        ("nice -n 5 rm x", "delete"),
        ("xargs -I {} rm {}", "delete"),
        ("xargs -n 1 rm x", "delete"),
        ("env -u FOO rm x", "delete"),
        ("nice -n 5 ls", "run_commands"),
    ],
)
def test_classification_unwraps_what_the_command_runs(command: str, kind: ShellKind) -> None:
    """review-424-r3 N1: M3 regressed on flag clusters, git globals,
    find -exec delete commands, curl clusters and prefix flag values."""
    assert classify_shell(command).kind == kind


def test_kill_and_wait_is_bounded_when_a_descendant_holds_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-424-r3 N2: process.wait() does not return while a detached
    descendant holds stdout, so a timeout_s=2 run returned after 12.35 s;
    the reap is bounded and reports the descendant may remain."""
    monkeypatch.setattr(runner_module, "kill_tree", lambda pid, reaped=False: False)  # type: ignore[arg-type]
    monkeypatch.setattr(runner_module, "_KILL_WAIT_SECONDS", 0.05)

    class HeldProcess:
        pid = 424242
        returncode = None

        async def wait(self) -> int:
            await asyncio.Event().wait()
            return 0

    async def scenario() -> bool:
        runner = ShellRunner(
            helper_path=lambda: None,
            home=tmp_path,
            data_dir=tmp_path,
            shell_path="/bin/sh",
            sandbox_exec="/usr/bin/sandbox-exec",
            login_env={},
        )
        job = runner_module._Job(  # type: ignore[attr-defined]
            "held",
            cast("asyncio.subprocess.Process", HeldProcess()),
            OutputWindow(),
            asyncio.create_task(asyncio.sleep(0)),
            time.monotonic(),
            owner="chat",
        )
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            return await runner._kill_and_wait(job)  # type: ignore[attr-defined]

    assert asyncio.run(scenario()) is True


def test_the_notifier_wires_the_command_kind_to_the_open_category(tmp_path: Path) -> None:
    """review-424-r3: the engine notifier itself, not only the payload
    helper, posts APPROVAL_OPEN for a command-kind approval and keeps
    APPROVAL for other cards."""
    from maxd.approvals.types import Approval, ApprovalDetail
    from maxd.json_types import JsonObject
    from maxd.notify.notifier import PushNotifier, drain
    from maxd.notify.sender import PushOptions
    from maxd.run_watchers import RunWatchers
    from maxd.settings import Settings
    from maxd.store import DeviceTokenStore
    from maxd.store.goals import ScheduleStore

    sent: list[JsonObject] = []
    # Every push reads the needs-you badge from the store (task 334).
    store_path = Settings(data_dir=tmp_path).database_path
    DeviceTokenStore(store_path).initialize()

    class FakeSender:
        async def send(
            self, token: str, environment: object, options: PushOptions, payload: JsonObject
        ) -> str:
            del token, environment, options
            sent.append(payload)
            return "delivered"

        async def aclose(self) -> None:
            return None

    class FakeDevices:
        database_path = store_path

        def push_targets(self) -> list[object]:
            from types import SimpleNamespace

            return [SimpleNamespace(token="device", environment="sandbox")]

        def clear_push_token(self, token: str) -> None:
            del token

    def approval(details: tuple[ApprovalDetail, ...]) -> Approval:
        # A title key whose push may offer Allow (task 319), so only the
        # command row decides the category here.
        return Approval(
            title_key="browser_open_site",
            id="a1",
            run_id="run-1",
            tool="shell_run",
            category="delete",
            summary="Run a command?",
            status="pending",
            categories=("delete",),
            created_at="2026-12-14T00:00:00+00:00",
            decided_at=None,
            decided_by_device=None,
            conversation_id="chat-1",
            details=details,
        )

    async def scenario() -> None:
        notifier = PushNotifier(
            cast("object", FakeSender()),  # type: ignore[arg-type]
            cast("DeviceTokenStore", FakeDevices()),
            cast("ScheduleStore", object()),
            60,
            RunWatchers(),
            PushPreferenceStore(Path(tempfile.gettempdir()) / "max-review424-r3" / "maxd.sqlite3"),
        )
        await notifier.approval_needed(
            approval((ApprovalDetail("Command", "rm x", kind="command"),))
        )
        await notifier.approval_needed(approval((ApprovalDetail("Site", "example.com"),)))
        await drain(notifier._tasks)  # type: ignore[attr-defined]

    asyncio.run(scenario())
    # Background wake-ups (task 407) ride beside the alerts and carry no category.
    categories: list[str] = [
        str(payload["aps"]["category"])  # type: ignore[index]
        for payload in sent
        if payload.get("kind") != "background"
    ]
    assert categories == ["APPROVAL_OPEN", "APPROVAL"]


def test_deleting_a_chat_kills_its_background_jobs(tmp_path: Path) -> None:
    """review-424-r3: a background job belongs to its chat, so deleting
    the chat kills the job instead of leaving it running ownerless."""
    import os
    import stat

    from maxd.agent.run_context import ConversationTaint, RunContext
    from maxd.agent.tools.shell import ShellTools
    from support.gates import FullAutoGate

    home = tmp_path / "home"
    home.mkdir()
    helper = tmp_path / "fake-helper"
    helper.write_text(
        "#!/usr/bin/env python3\nimport os, sys\nargs = sys.argv[2:]\n"
        "args = args[3:] if os.path.basename(args[0]) == 'sandbox-exec' else args\n"
        "os.execvp(args[0], args)\n",
        encoding="utf-8",
    )
    helper.chmod(helper.stat().st_mode | stat.S_IXUSR)
    runner = ShellRunner(
        helper_path=lambda: str(helper),
        home=home,
        data_dir=home / "data",
        shell_path="/bin/sh",
        sandbox_exec="/usr/bin/sandbox-exec",
        login_env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
    )
    tools = ShellTools(
        FullAutoGate(),  # type: ignore[arg-type]
        runner,
        home,
        home / "data",
        tainted=lambda run: True,
    )
    pid_file = tmp_path / "job.pid"

    async def scenario() -> None:
        registry = tools.registry()
        run = RunContext("r3-run", "full_auto", None, "doomed-chat", ConversationTaint(False))
        started = await registry.call(
            run,
            "shell_run",
            {"command": f"echo $$ > {pid_file}; sleep 30", "background": True},
        )
        assert "job " in started.text
        for _ in range(100):
            if pid_file.exists():
                break
            await asyncio.sleep(0.05)
        await tools.kill_chat_jobs("doomed-chat")

    asyncio.run(scenario())
    pid = int(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
