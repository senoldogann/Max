"""Unregistered, run-gated host probe; never accepts model commands or paths."""

from collections.abc import Callable
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.taint import mark_tainted
from maxd.shell.pty_host import open_echo_host
from maxd.shell.pty_session import PtySession, PtySessionUnavailable
from maxd.store.conversation_taint import ConversationTaintStore


async def open_terminal_probe(
    run: RunContext,
    gate: Gate,
    taint: ConversationTaintStore,
    helper: str,
    home: Path,
    *,
    live: Callable[[], bool],
) -> PtySession:
    """Run a local fixed-echo fixture through the existing command gate."""
    if not live():
        raise PtySessionUnavailable("This terminal session is not available to the run.")
    await mark_tainted(taint, run)
    target = ToolTarget(
        "", "shell_run", command="/bin/cat", cwd=str(home), shell_kinds=frozenset({"run_commands"})
    )
    decision = await gate.check(run, "shell_run", target)
    if not decision.allowed:
        raise PtySessionUnavailable(decision.reason or "The terminal command was not approved.")
    if decision.live is None:
        raise PtySessionUnavailable("The terminal command's approval cannot be rechecked.")

    return await open_echo_host(
        helper, home, home / "max", owner_run=run.run_id, live=live, approved=decision.live
    )
