import asyncio
from collections.abc import Callable
from time import monotonic

import pytest

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject, JsonValue
from maxd.desktop.input import Step
from maxd.desktop.service import (
    DesktopError,
    DesktopService,
    PreparedControl,
    ResolvedApp,
    Snapshot,
)
from maxd.desktop.view import AxNode
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat")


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
        #: The bundle an open step resolves a name to.
        self.opens_as: dict[str, str] = {}
        #: Path notes the prepared steps return, in order (task 609).
        self.path_notes: list[str | None] = []
        self.fail_after: int | None = None
        self.reads: list[str | None] = []

    def identify(self, app: str | None) -> str:
        return app or "test.editor"

    def resolve_open(self, app: str) -> ResolvedApp:
        bundle = self.opens_as.get(app, app)
        return ResolvedApp(bundle, bundle)

    def window_key(self, app: str | None) -> int | None:
        return 42

    def read(self, app: str | None) -> Snapshot:
        self.reads.append(app)
        if self.look_error is not None:
            raise self.look_error
        return Snapshot("test.editor", 2, AxNode("AXButton", 42, title=self.title), False)

    def focus(self, app: str) -> str:
        self.applied.append("focus")
        return app

    def open(self, app: str, live: Callable[[], bool]) -> str:
        self.applied.append("open")
        return self.opens_as.get(app, app)

    def restore_focus(self) -> str | None:
        self.applied.append("restore_focus")
        self.restore_lock_held = self.service.actions.locked() if self.service else None
        if self.restore_error is not None:
            raise self.restore_error
        return self.restore_to

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no menu or key_combo step in this test")

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        def act() -> str | None:
            if self.fail_after is not None and len(self.applied) >= self.fail_after:
                raise DesktopError("the step failed")
            self.applied.append(step.action)
            return self.path_notes.pop(0) if self.path_notes else None

        return PreparedControl(ActionIdentity(self.front, "AXButton", self.title, ()), act)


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


def test_an_open_step_looks_at_the_bundle_it_opened() -> None:
    """Task 323: an open step may name the app; the look after it reads its bundle."""

    async def scenario() -> None:
        driver = Driver()
        driver.opens_as = {"TextEdit": "com.apple.TextEdit"}
        driver.restore_to = "test.editor"
        gate = DenySend()
        service = DesktopService(driver, monotonic)
        driver.service = service
        try:
            tools = DesktopTools(service, gate).registry()
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "open", "app": "TextEdit"}]}
            )
            assert not result.is_error
            assert result.text.startswith(
                "Focus: com.apple.TextEdit came to the front for this step; "
                "test.editor is in front again."
            )
            assert driver.applied == ["open", "restore_focus"]
            assert driver.reads == ["com.apple.TextEdit"]
            # Gated on the resolved bundle ID, never the raw name (task 323).
            assert gate.targets == [
                ToolTarget(
                    "", "open", name="com.apple.TextEdit", app_bundle_id="com.apple.TextEdit"
                )
            ]
        finally:
            await service.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("action", ["open", "focus"])
def test_an_app_step_is_never_part_of_a_batch(action: str) -> None:
    async def scenario() -> None:
        driver = Driver()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            result = await tools.call(
                _RUN,
                "desktop_act",
                {
                    "steps": [
                        {"action": action, "app": "test.other"},
                        {"action": "click", "ref": "a1"},
                    ]
                },
            )
            assert result.is_error
            assert "on its own" in result.text
            assert driver.applied == []
        finally:
            await service.close()

    asyncio.run(scenario())


def test_an_open_step_with_a_path_is_refused_before_the_gate() -> None:
    async def scenario() -> None:
        driver = Driver()
        gate = DenySend()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, gate).registry()
            result = await tools.call(
                _RUN,
                "desktop_act",
                {"steps": [{"action": "open", "app": "/Applications/Mail.app"}]},
            )
            assert result.is_error
            # The specific refusal reaches the model, not the generic line.
            assert "never a file, folder or link" in result.text
            assert gate.targets == []
            assert driver.applied == []
        finally:
            await service.close()

    asyncio.run(scenario())


def test_batch_result_names_distinct_consecutive_paths_once() -> None:
    """Task 609: the batch result says which path its steps took."""

    async def scenario() -> None:
        driver = Driver()
        driver.path_notes = ["Path: cua (background)", "Path: cua (background)", "Path: pid"]
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            step: dict[str, JsonValue] = {"action": "click", "ref": "a1"}
            steps: list[JsonValue] = [step, step, step]
            arguments: JsonObject = {"steps": steps}
            result = await tools.call(_RUN, "desktop_act", arguments)
            assert not result.is_error, result.text
            lines = result.text.splitlines()
            assert lines[0] == "Path: cua (background)"
            assert lines[1] == "Path: pid"
            assert result.text.count("Path: cua") == 1
        finally:
            await service.close()

    asyncio.run(scenario())


def test_failed_batch_result_still_names_the_path_taken() -> None:
    async def scenario() -> None:
        driver = Driver()
        driver.path_notes = ["Path: real (owner away)"]
        driver.fail_after = 1
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            step: dict[str, JsonValue] = {"action": "click", "ref": "a1"}
            steps: list[JsonValue] = [step, step]
            arguments: JsonObject = {"steps": steps}
            result = await tools.call(_RUN, "desktop_act", arguments)
            assert result.is_error
            assert "Steps completed: 1." in result.text
            assert "Path: real (owner away)" in result.text
        finally:
            await service.close()

    asyncio.run(scenario())
