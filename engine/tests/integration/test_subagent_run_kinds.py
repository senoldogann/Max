"""Which runs may start the CLI's sub-agents (task 547).

Chat, scheduled, hook and resume runs get them; the memory tidy run, a skill run,
Go runs and tool-free text jobs never do. The launcher is the one ``app.py`` builds,
so the test pins the real wiring, and ``execute_run`` is replaced by a recorder:
whether a run may start sub-agents is fixed in its plan's tool access, which the
provider's ``McpConnection.sub_agents`` is leased from.
"""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.registry import ToolRegistry
from maxd.api import app as app_module
from maxd.api import run_launch
from maxd.api.app import MemoryMaintenance
from maxd.api.run_launch import RunLauncher
from maxd.api.run_stream import RunPlan, RunToolAccess
from maxd.api.text_job import TextJob
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.writer import MemoryWriter
from maxd.providers.base import Provider
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.goals import ScheduleStore
from maxd.store.skills import Skill, SkillStore
from support.waits import HANG_GUARD_SECONDS

type Recorded = list[tuple[str, bool]]


def _sub_agents(plan: RunPlan) -> bool:
    return isinstance(plan.access, RunToolAccess) and plan.access.sub_agents


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch) -> Recorded:
    """Each started run's first message text and whether its plan may start sub-agents."""
    runs: Recorded = []

    async def record(*args: object, **_kwargs: object) -> None:
        settings, run, plan = cast(Settings, args[0]), cast(Run, args[3]), cast(RunPlan, args[4])
        runs.append((run.id, _sub_agents(plan)))
        # Ended as a cut-off run, so the chat run can be resumed and every place frees.
        RunStore(settings.database_path).try_interrupt_run(run.id, "recorded")

    monkeypatch.setattr(run_launch, "execute_run", record)
    return runs


def _launcher(settings: Settings, with_mcp: bool) -> RunLauncher:
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    browser = BrowserService(
        BrowserConfig(settings.data_dir / "profile", settings.data_dir / "runs"),
        None,
        HANDOFF_KEEP_SECONDS,
    )
    mcp = LocalMcp(browser, ToolRegistry(()), RunTokens()) if with_mcp else None
    _, _, launcher = app_module._build_launcher(  # pyright: ignore[reportPrivateUsage]
        settings, cast(Provider, object()), mcp, None, browser, SystemClock()
    )
    return launcher


async def _settle(launcher: RunLauncher) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while launcher.tasks:
            await asyncio.sleep(0.01)


def _chat(settings: Settings, launcher: RunLauncher, text: str) -> str:
    chat = ConversationStore(settings.database_path).create_conversation(text)
    run_id = launcher.interactive(chat.id, text, None, ())
    assert run_id is not None
    return run_id


def _tidy(settings: Settings, launcher: RunLauncher) -> None:
    """The tidy run through ``app.py``'s own wiring of its tool endpoint."""
    started: list[Callable[[str], object]] = []

    def start_with(start: Callable[[str], object], *_: object) -> None:
        started.append(start)

    def changed(*_: object) -> None:
        """The size recheck the PR's startup path calls; this test only needs the tidy start."""

    state = SimpleNamespace(start_with=start_with, changed=changed)
    memory = SimpleNamespace(mcp=SimpleNamespace(tokens=RunTokens()), state=state, writer=None)
    app_module._start_memory_maintenance(  # pyright: ignore[reportPrivateUsage]
        settings,
        launcher,
        cast(MemoryMaintenance, memory),
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR),
        cast(MemoryWriter, SimpleNamespace()),
        None,
    )
    [start] = started
    start("a memory snapshot")


async def _claude_runs(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    launcher = _launcher(settings, with_mcp=True)
    ids: dict[str, str] = {"chat": _chat(settings, launcher, "hello")}
    await _settle(launcher)
    schedules = ScheduleStore(settings.database_path)
    now = datetime.now(UTC)
    soon = now + timedelta(minutes=5)
    due = schedules.create(ScheduleSpec(prompt="Check", kind="once", run_at=soon), now)
    launcher.scheduled(DueSlot(due, soon))
    await _settle(launcher)
    hooked = schedules.create(ScheduleSpec(prompt="On a hook", kind="once", run_at=soon), now)
    call = launcher.hook(hooked.id, "payload")
    await _settle(launcher)
    assert call.run_id is not None
    ids["hook"] = call.run_id
    outcome, resumed = launcher.resume_run(ids["chat"])
    assert outcome == "created" and resumed is not None
    ids["resume"] = resumed
    await _settle(launcher)
    skill = Skill("skill-1", "tidy-desk", 1, "Tidy", "Tidy the desk.", None)

    def invocation_skill(*_args: object) -> Skill:
        return skill

    with monkeypatch.context() as patch:
        patch.setattr(SkillStore, "invocation_skill", invocation_skill)
        launcher.skills_enabled = True
        ids["skill"] = _chat(settings, launcher, "/tidy-desk now")
        await _settle(launcher)
    _tidy(settings, launcher)
    await _settle(launcher)
    job = launcher.text_job(TextJob("Ideas", "ideas", "Suggest.", "data", lambda text: text))
    assert job is not None
    ids["text_job"] = job
    await _settle(launcher)
    return ids


def test_only_chat_scheduled_hook_and_resume_runs_get_sub_agents(
    tmp_path: Path, recorded: Recorded, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found in the review of the round-3 merge: only a hand-built ``McpConnection``
    was tested, so nothing pinned ``sub_agents=True`` on the chat endpoint or
    ``False`` on a skill or tidy run."""
    settings = Settings(data_dir=tmp_path)
    ids = asyncio.run(_claude_runs(settings, monkeypatch))
    order = ["chat", "scheduled", "hook", "resume", "skill", "tidy", "text_job"]
    assert [run_id for run_id, _ in recorded][order.index("hook")] == ids["hook"]
    assert [run_id for run_id, _ in recorded][order.index("skill")] == ids["skill"]
    assert dict(zip(order, (allowed for _, allowed in recorded), strict=True)) == {
        "chat": True,
        "scheduled": True,
        "hook": True,
        "resume": True,
        "skill": False,
        "tidy": False,
        "text_job": False,
    }


def test_go_runs_get_no_sub_agents(tmp_path: Path, recorded: Recorded) -> None:
    """A Go run is served without Max's MCP endpoint, as ``main.py`` builds it."""
    settings = Settings(data_dir=tmp_path, provider="opencode-go")

    async def go() -> None:
        launcher = _launcher(settings, with_mcp=False)
        _chat(settings, launcher, "hello")
        await _settle(launcher)

    asyncio.run(go())
    assert [allowed for _, allowed in recorded] == [False]
