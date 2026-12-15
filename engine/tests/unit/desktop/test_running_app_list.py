"""Task 610: app discovery does not expose protected apps, pids or paths."""

import asyncio

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop_apps import DesktopApps, app_rows
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.desktop.apps import AppInfo
from maxd.step_refused import StepRefusal


def test_only_regular_usable_apps_are_named() -> None:
    candidates = [
        AppInfo(1, "Notes", "com.apple.Notes", "Notes", "/fixture/private", True),
        AppInfo(2, "Debug", "com.fixture.hidden", "", "/fixture/private", False),
        AppInfo(3, "Max", "dev.senoldogan.max", "", "", True),
        AppInfo(4, "Passwords", "com.apple.Passwords", "", "", True),
        AppInfo(5, "Setup", None, "", "", True),
        AppInfo(6, "Notes twin", "com.apple.notes", "", "", True),
    ]
    assert app_rows(candidates) == [{"name": "Notes", "bundle_id": "com.apple.Notes"}]


def test_blocked_listing_carries_its_typed_refusal() -> None:
    """Found merging main into PR 518 (task 610): desktop_apps answered a
    Block with plain text, so the registry wrapper recorded no
    ``step_refused`` event for it, unlike every other gated tool (task 387)."""
    refusal = StepRefusal("blocked_by_policy", ("desktop_control",), "desktop_control_app")

    class _Blocked:
        async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
            return GateDecision(False, "Blocked by permissions.", step_refusal=refusal)

        def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
            return False

    tools = DesktopApps(_Blocked(), running=lambda: [])
    result = asyncio.run(
        tools.list_apps(RunContext("run-1", "full_auto", None, "c", ConversationTaint(False)), {})
    )
    assert result.is_error and result.refusal == refusal
