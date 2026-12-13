"""The shell tools over a real policy gate, for the task 321 tests."""

import asyncio
import shutil
import subprocess
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.agent.tools.shell import ShellTools
from maxd.approvals.types import Approval
from maxd.hands.sandbox import SandboxPaths, sandbox_paths
from maxd.store.conversation_taint import ConversationTaintStore
from support.policy_fixture import PolicyFixture

#: A pass-through "helper" for tests that need the sandbox but not the
#: disclaim: ``env`` runs its arguments as they are.
PASS_THROUGH = Path("/usr/bin/env")
HELPER_SOURCE = Path(__file__).parents[3] / "apps" / "spawn" / "max_spawn.c"


def build_helper(folder: Path) -> Path:
    """Compile Max's spawn helper with the system compiler."""
    compiler = shutil.which("cc")
    assert compiler is not None, "the spawn helper tests need cc (Xcode command line tools)"
    out = folder / "max-spawn"
    subprocess.run(
        [compiler, "-Wall", "-Werror", "-O2", "-o", str(out), str(HELPER_SOURCE)],
        check=True,
        timeout=120,
    )
    return out


def shell_tools(fixture: PolicyFixture, helper: Path | None, workspace: Path) -> ShellTools:
    """The shell tools over ``fixture``'s gate, with ``workspace`` as the Max workspace."""
    data_dir = fixture.settings.data_dir

    def paths() -> SandboxPaths:
        return sandbox_paths(Path.home(), data_dir, Path("/Applications/Max.app"), None)

    taint = ConversationTaintStore(fixture.settings.database_path)
    return ShellTools(fixture.gate, helper, paths, taint, workspace)


async def call(tools: ShellTools, run: RunContext, name: str, arguments: JsonObject) -> ToolResult:
    return await tools.registry().call(run, name, arguments)


async def pending_card(fixture: PolicyFixture) -> Approval:
    """Wait for the one pending card and return it."""
    for _ in range(200):
        pending = fixture.store.list(["pending"], 10)
        if pending:
            [card] = pending
            return card
        await asyncio.sleep(0.02)
    raise AssertionError("no approval card appeared")


async def answer_card(fixture: PolicyFixture, allow: bool) -> None:
    """Wait for the one pending card, then allow or deny it."""
    for _ in range(200):
        pending = fixture.store.list(["pending"], 10)
        if pending:
            assert fixture.broker.decide(pending[0].id, allow, fixture.device_id, None)
            return
        await asyncio.sleep(0.02)
    raise AssertionError("no approval card appeared")
