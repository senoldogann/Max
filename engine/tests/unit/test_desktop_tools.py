import asyncio
from time import monotonic

import pytest

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopError, DesktopService, PreparedControl, Snapshot
from maxd.desktop.view import AxNode
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_RUN = RunContext("fixture", "full_auto", None)


class Driver:
    def __init__(self) -> None:
        self.applied: list[str] = []
        self.title = "Send"
        self.front = "test.editor"
        self.service: DesktopService | None = None
        self.restore_error: Exception | None = None
        self.look_error: Exception | None = None
        self.restore_lock_held: bool | None = None
        self.restore_to: str | None = None

    def identify(self, app: str | None) -> str:
        return "test.editor"

    def window_key(self, app: str | None) -> int | None:
        return 42

    def read(self, app: str | None) -> Snapshot:
        if self.look_error is not None:
            raise self.look_error
        return Snapshot("test.editor", 2, AxNode("AXButton", 42, title=self.title), False)

    def focus(self, app: str) -> None:
        self.applied.append("focus")

    def restore_focus(self) -> str | None:
        self.applied.append("restore_focus")
        self.restore_lock_held = self.service.actions.locked() if self.service else None
        if self.restore_error is not None:
            raise self.restore_error
        return self.restore_to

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
        service = DesktopService(driver, monotonic)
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
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, gate).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            pending = asyncio.create_task(
                tools.call(_RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
            )
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await gate.waiting.wait()
                driver.title = "Delete"
                assert not (await tools.call(_RUN, "desktop_look", {})).is_error
                gate.proceed.set()
                result = await pending
            assert result.is_error and "changed while waiting" in result.text
            # No input; only the batch's focus restore, which finds nothing to do.
            assert driver.applied == ["restore_focus"]
        finally:
            gate.proceed.set()
            await service.close()

    asyncio.run(scenario())


def test_a_focus_step_restores_under_the_lock_and_says_so() -> None:
    async def scenario() -> None:
        driver = Driver()
        driver.restore_to = "test.editor"
        service = DesktopService(driver, monotonic)
        driver.service = service
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "focus", "app": "test.other"}]}
            )
            assert not result.is_error
            assert "test.other came to the front for this step" in result.text
            assert "test.editor is in front again" in result.text
            assert driver.restore_lock_held is True
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_click_from_max_window_puts_max_back_and_says_so() -> None:
    # Max was in front, so the click brought its target forward (task 208);
    # the batch's restore puts Max back and the model hears about it.
    async def scenario() -> None:
        driver = Driver()
        driver.restore_to = "dev.senoldogan.max"
        service = DesktopService(driver, monotonic)
        driver.service = service
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]}
            )
            assert not result.is_error
            assert result.text.startswith("Focus: dev.senoldogan.max is in front again.")
            assert driver.applied == ["click", "restore_focus"]
            assert driver.restore_lock_held is True
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_failed_restore_is_reported_in_the_step_text() -> None:
    async def scenario() -> None:
        driver = Driver()
        driver.restore_error = DesktopError("activate failed")
        service = DesktopService(driver, monotonic)
        driver.service = service
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "focus", "app": "test.other"}]}
            )
            assert not result.is_error
            assert "the app you had in front could not be brought back" in result.text
            assert driver.restore_lock_held is True
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_failed_restore_never_replaces_the_original_error() -> None:
    async def scenario() -> None:
        driver = Driver()
        driver.restore_error = DesktopError("activate failed")
        driver.look_error = DesktopError("The desktop changed.")
        service = DesktopService(driver, monotonic)
        driver.service = service
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "focus", "app": "test.other"}]}
            )
            assert result.is_error
            assert "The desktop changed." in result.text
            assert "Steps completed: 1" in result.text
            assert "the app you had in front could not be brought back" in result.text
            # One restore per focus step: a second one would find nothing
            # remembered and report a focus the owner never had.
            assert driver.applied.count("restore_focus") == 1
            assert driver.restore_lock_held is True
        finally:
            await service.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("change", ["name", "front_app"])
def test_desktop_live_identity_change_without_a_new_view(change: str) -> None:
    async def scenario() -> None:
        driver = Driver()
        gate = RefreshOnApproval()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, gate).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            pending = asyncio.create_task(
                tools.call(_RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
            )
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await gate.waiting.wait()
                if change == "name":
                    driver.title = "Delete"
                else:
                    driver.front = "test.other.app"
                gate.proceed.set()
                result = await pending
            assert result.is_error and "changed while waiting" in result.text
            assert "Steps completed: 0" in result.text
            # No input; only the batch's focus restore, which finds nothing to do.
            assert driver.applied == ["restore_focus"]
        finally:
            gate.proceed.set()
            await service.close()

    asyncio.run(scenario())
