"""desktop_point guide mode (task 692): points at a ref, posts no input,
gates as a look, and hides from model captures like the acting arrow."""

import asyncio
from pathlib import Path
from time import monotonic

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.registry import JsonObject
from maxd.desktop.pointer import PointerCommand, guide_command, hide_command, read_command
from maxd.desktop.service import DesktopService
from support.gates import FullAutoGate
from support.policy_fixture import PolicyFixture
from unit.desktop.test_pointer import _RUN, _Driver, _overlay, _Process  # pyright: ignore[reportPrivateUsage]


def test_point_guides_to_the_ref_and_posts_no_input() -> None:
    async def scenario() -> None:
        driver, process = _Driver(), _Process()
        service = DesktopService(driver, monotonic, _overlay(process))
        tools = DesktopTools(service, FullAutoGate(), None).registry()
        try:
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            result = await tools.call(
                _RUN, "desktop_point", {"ref": "a2", "label": "The Send button"}
            )
            assert not result.is_error, result.text
            assert driver.applied == []  # prepare/native input never ran
            guide = process.commands()[-1]
            assert guide == PointerCommand(
                op="guide", x=100.0, y=50.0, width=80.0, height=24.0,
                style="point", label="The Send button",
            )  # fmt: skip
            args: JsonObject = {"ref": "a2", "style": "highlight", "label": "Send"}
            boxed = await tools.call(_RUN, "desktop_point", args)
            assert not boxed.is_error and process.commands()[-1].style == "highlight"
            # The next act's move replaces the guide (helper hides it on move/rest).
            acted = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "click", "ref": "a2"}]}
            )
            assert not acted.is_error, acted.text
            assert [c.op for c in process.commands()] == ["guide", "guide", "move", "thinking"]
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_stale_or_foreign_ref_and_coordinates_are_refused() -> None:
    async def scenario() -> None:
        driver, process = _Driver(), _Process()
        service = DesktopService(driver, monotonic, _overlay(process))
        tools = DesktopTools(service, FullAutoGate(), None).registry()
        other = RunContext("other", "full_auto", None, "chat", ConversationTaint(False))
        try:
            early = await tools.call(_RUN, "desktop_point", {"ref": "a2"})
            assert early.is_error and "Look at the app" in early.text
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            cases: list[tuple[RunContext, JsonObject]] = [
                (_RUN, {"ref": "a99"}),  # never issued
                (other, {"ref": "a2"}),  # another run's ref
                (_RUN, {"ref": "a2", "x": 10, "y": 10}),  # no model coordinates
                (_RUN, {"ref": "a2", "label": "x" * 61}),
                (_RUN, {"ref": "a2", "style": "arrow"}),
            ]
            for run, args in cases:
                refused = await tools.call(run, "desktop_point", args)
                assert refused.is_error, args
            assert process.commands() == [] and driver.applied == []
        finally:
            await service.close()

    asyncio.run(scenario())


def test_a_block_on_desktop_control_refuses_the_guide(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        driver, process = _Driver(), _Process()
        service = DesktopService(driver, monotonic, _overlay(process))
        try:
            tools = DesktopTools(service, fixture.gate, None).registry()
            run = fixture.run("full_auto")
            assert not (await tools.call(run, "desktop_look", {})).is_error
            fixture.set_policy("desktop_control", "block")
            result = await tools.call(run, "desktop_point", {"ref": "a2", "label": "Send"})
            assert result.is_error and "Blocked by permissions: desktop_control" in result.text
            assert process.commands() == []
        finally:
            await service.close()

    asyncio.run(scenario())


def test_the_guide_is_hidden_from_a_model_capture() -> None:
    async def scenario() -> None:
        driver, process = _Driver(), _Process()
        service = DesktopService(driver, monotonic, _overlay(process))
        tools = DesktopTools(service, FullAutoGate(), None).registry()
        try:
            assert not (await tools.call(_RUN, "desktop_look", {})).is_error
            assert not (await tools.call(_RUN, "desktop_point", {"ref": "a2"})).is_error

            async def answer() -> None:
                await asyncio.sleep(0)
                process.stdout.feed_data(b"hidden 1\n")

            answering = asyncio.create_task(answer())
            async with service.pointer_hidden():
                assert process.commands()[-1] == hide_command(1)
            await answering
            assert process.commands()[-1].op == "reveal"
        finally:
            await service.close()

    asyncio.run(scenario())


def test_the_guide_command_is_one_line_and_round_trips() -> None:
    command = guide_command((1.0, 2.0, 30.0, 10.0), "highlight", "a\n b " + "x" * 80)
    assert len(command.label) == 56 and command.label.endswith("…")
    assert read_command(command.model_dump_json()) == command
