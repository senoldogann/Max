import asyncio

from maxd.agent.run_context import RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopService, Snapshot
from maxd.desktop.view import AxNode

_RUN = RunContext("fixture", "full_auto", None)


class Driver:
    def __init__(self) -> None:
        self.applied: list[str] = []
        self.title = "Send"

    def identify(self, app: str | None) -> str:
        return "test.editor"

    def read(self, app: str | None) -> Snapshot:
        return Snapshot("test.editor", 2, AxNode("AXButton", 42, title=self.title), False)

    def focus(self, app: str) -> None:
        self.applied.append("focus")

    def perform(self, snapshot: Snapshot, key: int, step: Step) -> None:
        self.applied.append(step.action)


class DenySend:
    def __init__(self) -> None:
        self.targets: list[ToolTarget] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.targets.append(target)
        return GateDecision(target.name != "Send", "Owner approval required.")


def test_ref_is_classified_before_native_input() -> None:
    async def scenario() -> None:
        driver = Driver()
        gate = DenySend()
        service = DesktopService(driver)
        try:
            tools = DesktopTools(service, gate).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            result = await tools.call(
                _RUN,
                "desktop_act",
                {"steps": [{"action": "click", "ref": "a1"}]},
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


def test_refresh_during_approval_never_retargets_or_presses() -> None:
    async def scenario() -> None:
        driver = Driver()
        gate = RefreshOnApproval()
        service = DesktopService(driver)
        try:
            tools = DesktopTools(service, gate).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            pending = asyncio.create_task(
                tools.call(
                    _RUN,
                    "desktop_act",
                    {"steps": [{"action": "click", "ref": "a1"}]},
                )
            )
            async with asyncio.timeout(1):
                await gate.waiting.wait()
                driver.title = "Delete"
                assert not (await tools.call(_RUN, "desktop_look", {})).is_error
                gate.proceed.set()
                result = await pending
            assert result.is_error and "view changed" in result.text
            assert not driver.applied
        finally:
            gate.proceed.set()
            await service.close()

    asyncio.run(scenario())
