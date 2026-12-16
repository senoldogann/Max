"""Max's own pointer (task 607): the pure command stream, the helper
client's fail-soft behaviour, and the desktop_act wiring."""

import asyncio
import logging
from collections.abc import Callable
from time import monotonic
from typing import cast

import pytest

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.desktop_approval_pointer import waiting_label
from maxd.agent.tools.gate import GateDecision
from maxd.agent.tools.registry import ToolRegistry
from maxd.desktop.input import Step
from maxd.desktop.pointer import (
    Fades,
    PointerCommand,
    PointerOverlay,
    command_for_step,
    hidden_line,
    hide_command,
    label_of,
    read_command,
    rest_command,
    thinking_command,
)
from maxd.desktop.pointer_look import arrow, curve_control, label_flips
from maxd.desktop.service import (
    DesktopRefusal,
    DesktopService,
    PreparedControl,
    ResolvedApp,
    Snapshot,
    hard_denied,
)
from maxd.desktop.view import AxNode, Frame
from support.gates import FullAutoGate

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))


def test_a_click_step_glides_to_the_centre_and_ripples() -> None:
    command = command_for_step("click", (120.0, 80.0), "Send", "en")
    assert command == PointerCommand(
        op="move", x=120.0, y=80.0, click=True, label="Max · clicks Send"
    )


def test_an_accessibility_step_is_shown_without_a_ripple() -> None:
    # Typing goes through accessibility and never moves the owner's
    # pointer; Max's arrow still goes to the field, labelled, and the
    # typed text itself is never the label.
    command = command_for_step("type", (10.0, 20.0), "Message", "en")
    assert command.op == "move" and not command.click
    assert command.label == "Max · types into Message"


def test_a_step_with_no_place_rocks_instead_of_gliding() -> None:
    for action in ("focus", "open", "key_combo"):
        assert command_for_step(action, None, "Mail", "en").op == "thinking"
    assert command_for_step("click", (float("nan"), 0.0), "Send", "en").op == "thinking"


def test_the_label_speaks_the_owners_language() -> None:
    assert label_of("click", "Gönder", "tr-TR") == "Max · tıklıyor: Gönder"
    assert label_of("click", "Lähetä", "fi_FI") == "Max · klikkaa Lähetä"
    assert label_of("click", "Send", "de-DE") == "Max · clicks Send"
    assert label_of("thinking", "", "tr") == "Max · düşünüyor"
    assert label_of("unknown", "Send", "en") == "Max"
    long = label_of("click", "x" * 200, "en")
    assert len(long) == 56 and long.endswith("…")


def test_commands_round_trip_as_one_json_line() -> None:
    for command in (
        command_for_step("scroll", (1.5, 2.5), "List", "en"),
        thinking_command("fi"),
        hide_command(3),
        rest_command(),
    ):
        assert read_command(command.model_dump_json()) == command
    assert read_command("not json") is None
    assert read_command('{"op":"teleport"}') is None
    assert hidden_line(3) == "hidden 3"


def test_the_glide_arcs_and_the_label_flips_at_the_edge() -> None:
    control = curve_control((0.0, 0.0), (100.0, 0.0))
    assert control[0] == 50.0 and control[1] == 20.0
    assert curve_control((5.0, 5.0), (5.0, 5.0)) == (5.0, 5.0)
    assert label_flips(900.0, 120.0, 1000.0)
    assert not label_flips(100.0, 120.0, 1000.0)
    assert arrow()[0] == (0.0, 0.0)


def test_fades_idle_after_the_last_step_and_rest_at_once() -> None:
    fades = Fades()
    first = fades.stepped()
    second = fades.stepped()
    assert not fades.due(first)  # a newer step put the fade off
    assert fades.revealed() == second  # a capture does not call it off
    assert fades.due(second)
    assert not fades.due(second)
    assert fades.revealed() is None


class _Stdin:
    def __init__(self, lines: list[bytes]) -> None:
        self._lines = lines
        self.closed = False

    def write(self, data: bytes) -> None:
        self._lines.append(data)

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class _Process:
    """A helper stand-in: records its input, answers hides."""

    def __init__(self) -> None:
        self.lines: list[bytes] = []
        self.stdin = _Stdin(self.lines)
        self.stdout = asyncio.StreamReader()
        self.returncode: int | None = None

    def commands(self) -> list[PointerCommand]:
        parsed = [read_command(line.decode()) for line in self.lines]
        return [command for command in parsed if command is not None]

    async def wait(self) -> int:
        self.returncode = 0
        return 0

    def kill(self) -> None:
        self.returncode = -9


def _overlay(process: _Process) -> PointerOverlay:
    return PointerOverlay(
        enabled=True,
        locale=lambda: "tr",
        spawn=cast(Callable[[], asyncio.subprocess.Process], lambda: process),
    )


def test_the_command_stream_move_hide_reveal_rest() -> None:
    async def scenario() -> None:
        process = _Process()
        overlay = _overlay(process)
        await overlay.show(command_for_step("click", (30.0, 40.0), "Gönder", overlay.locale))
        await overlay.show(thinking_command(overlay.locale))

        async def capture() -> None:
            # The hide is on the wire before the picture is taken, and
            # the block waited for the helper to say it hid.
            assert process.commands()[-1] == hide_command(1)

        async def answer() -> None:
            await asyncio.sleep(0)
            process.stdout.feed_data(b"hidden 1\n")

        answering = asyncio.create_task(answer())
        async with overlay.hidden():
            await capture()
        await answering
        await overlay.rest()
        await overlay.aclose()
        assert [command.op for command in process.commands()] == [
            "move",
            "thinking",
            "hide",
            "reveal",
            "rest",
        ]
        assert process.commands()[0].click
        assert process.commands()[0].label == "Max · tıklıyor: Gönder"
        assert process.stdin.closed

    asyncio.run(scenario())


def test_a_helper_that_cannot_start_only_costs_the_pointer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        def broken() -> asyncio.subprocess.Process:
            raise OSError("no helper")

        overlay = PointerOverlay(enabled=True, spawn=broken)
        with caplog.at_level(logging.WARNING):
            await overlay.show(command_for_step("click", (1.0, 2.0), "Send", "en"))
            await overlay.show(command_for_step("click", (3.0, 4.0), "Send", "en"))
            async with overlay.hidden():
                pass
            await overlay.rest()
        warnings = [r for r in caplog.records if r.message == "pointer_helper_unavailable"]
        assert len(warnings) == 1  # one warning, then silence

    asyncio.run(scenario())


class _Driver:
    def __init__(self, fail: bool = False, refuse: bool = False) -> None:
        self.applied: list[str] = []
        self.fail = fail
        self.refuse = refuse

    def identify(self, app: str | None) -> str:
        return app or "test.editor"

    def resolve_open(self, app: str) -> ResolvedApp:
        return ResolvedApp(app, app)

    def window_key(self, app: str | None) -> int | None:
        return 42

    def read(self, app: str | None) -> Snapshot:
        button = AxNode("AXButton", 7, title="Send", frame=Frame(100, 50, 80, 24))
        window = AxNode("AXWindow", 42, title="Mail", children=(button,))
        return Snapshot("test.editor", 2, window, False)

    def focus(self, app: str) -> str:
        return app

    def open(self, app: str, live: Callable[[], bool]) -> str:
        return app

    def restore_focus(self) -> str | None:
        return None

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no whole-app step here")

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        def act() -> None:
            if self.refuse:
                raise DesktopRefusal("Refused.", hard_denied("test.editor"))
            if self.fail:
                raise RuntimeError("stopped")
            self.applied.append(step.action)

        return PreparedControl(ActionIdentity("test.editor", "AXButton", "Send", ()), act)


def _tools(driver: _Driver, process: _Process) -> tuple[DesktopService, ToolRegistry]:
    service = DesktopService(driver, monotonic, _overlay(process))
    return service, DesktopTools(service, FullAutoGate(), None).registry()


def test_desktop_act_shows_each_step_then_thinks() -> None:
    async def scenario() -> None:
        driver, process = _Driver(), _Process()
        service, tools = _tools(driver, process)
        try:
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a2"}]}
            )
            assert not result.is_error, result.text
            assert driver.applied == ["click"]
            commands = process.commands()
            assert [command.op for command in commands] == ["move", "thinking"]
            # The button's centre, rippling, labelled in Turkish.
            assert (commands[0].x, commands[0].y, commands[0].click) == (140.0, 62.0, True)
            assert commands[0].label == "Max · tıklıyor: Send"
            assert commands[1].label == "Max · düşünüyor"
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_failed_batch_rests_the_pointer_at_once() -> None:
    async def scenario() -> None:
        driver, process = _Driver(fail=True), _Process()
        service, tools = _tools(driver, process)
        try:
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a2"}]}
            )
            assert result.is_error
            assert [command.op for command in process.commands()] == ["move", "rest"]
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_hard_deny_mid_batch_rests_the_pointer_and_keeps_its_refusal() -> None:
    """Found merging main into task 607: both sides changed the batch's
    failure path (the pointer rest here, the typed refusal of task 387
    on main), so one must not drop the other."""

    async def scenario() -> None:
        driver, process = _Driver(refuse=True), _Process()
        service, tools = _tools(driver, process)
        try:
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a2"}]}
            )
            assert result.is_error
            assert result.refusal == hard_denied("test.editor")
            assert [command.op for command in process.commands()] == ["move", "rest"]
        finally:
            await service.close()

    asyncio.run(scenario())


class _HoldingGate:
    """A gate that holds one desktop step open like a pending approval card."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.answer: asyncio.Future[GateDecision] | None = None

    async def check(self, run: RunContext, tool: str, target: object) -> GateDecision:
        if tool != "desktop_act":
            return GateDecision(True, live=lambda: True)
        self.started.set()
        assert self.answer is not None
        return await self.answer

    def asks_for_risk(self, run: RunContext, tool: str, target: object) -> bool:
        return False


async def _commands_until(process: _Process, count: int) -> list[PointerCommand]:
    for _ in range(100):
        commands = process.commands()
        if len(commands) >= count:
            return commands
        await asyncio.sleep(0.01)
    raise AssertionError("pointer command did not arrive")


def _held_tools(
    process: _Process,
) -> tuple[DesktopService, ToolRegistry, _HoldingGate]:
    gate = _HoldingGate()
    service = DesktopService(_Driver(), monotonic, _overlay(process))
    return service, DesktopTools(service, gate, None).registry(), gate


def test_the_approval_pointer_waits_at_the_ref_then_the_step_runs() -> None:
    async def scenario() -> None:
        process = _Process()
        service, tools, gate = _held_tools(process)
        try:
            gate.answer = asyncio.get_running_loop().create_future()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            task = asyncio.create_task(
                tools.call(_RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a2"}]})
            )
            await gate.started.wait()
            waiting = (await _commands_until(process, 1))[0]
            assert waiting == PointerCommand(
                op="move", x=140.0, y=62.0, click=False, label="Max · onay bekliyor"
            )
            gate.answer.set_result(GateDecision(True, live=lambda: True))
            result = await task
            assert not result.is_error, result.text
            commands = process.commands()
            assert [command.op for command in commands] == ["move", "move", "thinking"]
            assert commands[1].click and commands[1].label == "Max · tıklıyor: Send"
        finally:
            await service.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("reason", ["not approved", "expired"])
def test_a_refused_card_fades_the_approval_pointer(reason: str) -> None:
    async def scenario() -> None:
        process = _Process()
        service, tools, gate = _held_tools(process)
        try:
            gate.answer = asyncio.get_running_loop().create_future()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            task = asyncio.create_task(
                tools.call(_RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a2"}]})
            )
            await gate.started.wait()
            await _commands_until(process, 1)
            gate.answer.set_result(GateDecision(False, reason))
            result = await task
            assert result.is_error
            assert [command.op for command in process.commands()] == ["move", "rest"]
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_stopped_wait_fades_the_approval_pointer() -> None:
    async def scenario() -> None:
        process = _Process()
        service, tools, gate = _held_tools(process)
        try:
            gate.answer = asyncio.get_running_loop().create_future()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            task = asyncio.create_task(
                tools.call(_RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a2"}]})
            )
            await gate.started.wait()
            await _commands_until(process, 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert [command.op for command in process.commands()] == ["move", "rest"]
        finally:
            await service.close()

    asyncio.run(scenario())


def test_the_approval_label_speaks_the_owners_language() -> None:
    assert waiting_label("en-US") == "Max · waiting for approval"
    assert waiting_label("tr-TR") == "Max · onay bekliyor"
    assert waiting_label("fi_FI") == "Max · odottaa hyväksyntää"
    assert waiting_label("de-DE") == "Max · waiting for approval"


def test_an_unresolved_ref_shows_no_pointer_and_logs_the_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        process = _Process()
        service, tools, gate = _held_tools(process)
        try:
            gate.answer = asyncio.get_running_loop().create_future()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            task = asyncio.create_task(
                tools.call(
                    _RUN,
                    "desktop_act",
                    {"steps": [{"action": "menu", "path": ["File", "New"]}]},
                )
            )
            await gate.started.wait()
            await asyncio.sleep(0.1)
            assert process.commands() == []
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            await service.close()

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())
    records = [r for r in caplog.records if r.message == "desktop_approval_pointer_no_frame"]
    assert len(records) == 1
    assert getattr(records[0], "run_id", None) == _RUN.run_id


class _WaitingBroker:
    def __init__(self) -> None:
        self.run_ids: list[str] = []

    def waiting(self, run_id: str) -> bool:
        self.run_ids.append(run_id)
        return True


class _BrokerGate(_HoldingGate):
    def __init__(self) -> None:
        super().__init__()
        self.broker = _WaitingBroker()


class _OuterGate:
    def __init__(self, gate: _BrokerGate) -> None:
        self._gate = gate

    async def check(self, run: RunContext, tool: str, target: object) -> GateDecision:
        return await self._gate.check(run, tool, target)

    def asks_for_risk(self, run: RunContext, tool: str, target: object) -> bool:
        return self._gate.asks_for_risk(run, tool, target)


def test_a_wrapped_gate_uses_its_brokers_waiting_state() -> None:
    async def scenario() -> None:
        process = _Process()
        inner = _BrokerGate()
        outer = _OuterGate(inner)
        service = DesktopService(_Driver(), monotonic, _overlay(process))
        tools = DesktopTools(service, outer, None).registry()
        try:
            inner.answer = asyncio.get_running_loop().create_future()
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            task = asyncio.create_task(
                tools.call(_RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a2"}]})
            )
            await inner.started.wait()
            await _commands_until(process, 1)
            assert inner.broker.run_ids and inner.broker.run_ids[0] == _RUN.run_id
            inner.answer.set_result(GateDecision(False, "expired"))
            assert (await task).is_error
            assert [command.op for command in process.commands()] == ["move", "rest"]
        finally:
            await service.close()

    asyncio.run(scenario())
