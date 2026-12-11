import asyncio

import pytest

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopService, PreparedControl, Snapshot
from maxd.desktop.view import AxNode

_RUN = RunContext("fixture", "full_auto", None)


class Driver:
    def __init__(self) -> None:
        self.applied: list[str] = []
        self.title = "Send"
        self.front = "test.editor"

    def identify(self, app: str | None) -> str:
        return "test.editor"

    def read(self, app: str | None) -> Snapshot:
        return Snapshot("test.editor", 2, AxNode("AXButton", 42, title=self.title), False)

    def focus(self, app: str) -> None:
        self.applied.append("focus")

    def restore_focus(self) -> str | None:
        self.applied.append("restore_focus")
        return None

    def prepare(self, snapshot: Snapshot, key: int, step: Step) -> PreparedControl:
        return PreparedControl(
            ActionIdentity(self.front, "AXButton", self.title, ()),
            lambda: self.applied.append(step.action),
        )


class DenySend:
    def __init__(self) -> None:
        self.targets: list[ToolTarget] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.targets.append(target)
        return GateDecision(target.name != "Send", "Owner approval required.")

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def test_ref_is_classified_before_native_input() -> None:
    async def scenario() -> None:
        driver = Driver()
        gate = DenySend()
        service = DesktopService(driver)
        try:
            tools = DesktopTools(service, gate).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]}
            )
            assert result.is_error
            assert driver.applied == []
            assert gate.targets[-1] == ToolTarget(
                "", "click", "AXButton", "Send", app_bundle_id="test.editor"
            )
        finally:
            await service.close()

    asyncio.run(scenario())


class RefreshOnApproval:
    def __init__(self) -> None:
        self.waiting = asyncio.Event()
        self.proceed = asyncio.Event()

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        if tool == "desktop_act":
            self.waiting.set()
            await self.proceed.wait()
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def test_refresh_during_approval_never_retargets_or_presses() -> None:
    async def scenario() -> None:
        driver = Driver()
        gate = RefreshOnApproval()
        service = DesktopService(driver)
        try:
            tools = DesktopTools(service, gate).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            pending = asyncio.create_task(
                tools.call(_RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
            )
            async with asyncio.timeout(1):
                await gate.waiting.wait()
                driver.title = "Delete"
                assert not (await tools.call(_RUN, "desktop_look", {})).is_error
                gate.proceed.set()
                result = await pending
            assert result.is_error and "changed while waiting" in result.text
            assert not driver.applied
        finally:
            gate.proceed.set()
            await service.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("change", ["name", "front_app"])
def test_desktop_live_identity_change_without_a_new_view(change: str) -> None:
    async def scenario() -> None:
        driver = Driver()
        gate = RefreshOnApproval()
        service = DesktopService(driver)
        try:
            tools = DesktopTools(service, gate).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            pending = asyncio.create_task(
                tools.call(_RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
            )
            async with asyncio.timeout(1):
                await gate.waiting.wait()
                if change == "name":
                    driver.title = "Delete"
                else:
                    driver.front = "test.other.app"
                gate.proceed.set()
                result = await pending
            assert result.is_error and "changed while waiting" in result.text
            assert "Steps completed: 0" in result.text
            assert not driver.applied
        finally:
            gate.proceed.set()
            await service.close()

    asyncio.run(scenario())
