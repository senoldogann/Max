"""Task 330: menu, key_combo and select steps, the settle digest and dialogs first."""

import asyncio
from collections.abc import Callable
from time import monotonic

import pytest
from pydantic import ValidationError

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonValue
from maxd.desktop.input import Step, chord
from maxd.desktop.menus import match_title
from maxd.desktop.service import (
    DesktopService,
    PreparedControl,
    ResolvedApp,
    Snapshot,
)
from maxd.desktop.settle import tree_digest, wait_until_settled
from maxd.desktop.view import AxNode, Frame
from maxd.desktop.windows import modal_first

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))


@pytest.mark.parametrize(
    "arguments",
    [
        {"action": "menu", "path": ["File", "Save As…"]},
        {"action": "menu", "path": ["Format", "Font", "Bold"]},
        {"action": "key_combo", "key": "cmd+s"},
        {"action": "key_combo", "key": "opt+cmd+left"},
        {"action": "select", "ref": "a3", "option": "Plain Text"},
        {"action": "scroll", "ref": "a3", "delta": -200},
    ],
)
def test_new_steps_parse(arguments: dict[str, object]) -> None:
    assert Step.model_validate(arguments).action == arguments["action"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"action": "menu", "path": ["File"]},
        {"action": "menu", "path": []},
        {"action": "menu", "path": ["A", "B", "C", "D", "E", "F"]},
        {"action": "menu", "path": ["File", ""]},
        {"action": "menu", "path": ["File", "Save\nAs"]},
        {"action": "menu", "path": ["File", "Save"], "ref": "a1"},
        {"action": "menu"},
        {"action": "key_combo", "key": "return"},
        {"action": "key_combo", "key": "cmd+made-up"},
        {"action": "key_combo", "key": "alt+opt+s"},
        {"action": "key_combo", "key": "cmd+s", "ref": "a1"},
        {"action": "select", "ref": "a1"},
        {"action": "select", "option": "Plain Text"},
        {"action": "select", "ref": "a1", "option": "x", "text": "x"},
    ],
)
def test_new_steps_reject_wrong_fields(arguments: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Step.model_validate(arguments)


def test_opt_is_the_alt_modifier() -> None:
    assert chord("opt+a") == chord("alt+a") == (0, 1 << 19)
    assert chord("cmd+option+s") == (1, (1 << 20) | (1 << 19))


def _tree(value: str, key: int) -> AxNode:
    field = AxNode("AXTextArea", key + 1, value=value, frame=Frame(0, 0, 10, 10))
    return AxNode("AXWindow", key, title="Doc", children=(field,))


def test_the_settle_digest_ignores_keys_and_sees_changes() -> None:
    assert tree_digest(_tree("a", 1)) == tree_digest(_tree("a", 50))
    assert tree_digest(_tree("a", 1)) != tree_digest(_tree("b", 1))
    moved = AxNode("AXWindow", 1, title="Doc", frame=Frame(1, 0, 10, 10))
    assert tree_digest(moved) != tree_digest(AxNode("AXWindow", 1, title="Doc"))


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_the_settle_wait_stops_at_two_equal_digests() -> None:
    clock = _Clock()
    reads = iter(["a", "b", "c", "c", "d"])
    assert wait_until_settled(lambda: next(reads), clock.sleep, lambda: clock.now, 0.15, 2.0)
    assert clock.sleeps == [0.15, 0.15, 0.15]


def test_the_settle_wait_gives_up_at_the_cap() -> None:
    clock = _Clock()
    count = iter(range(1000))
    settled = wait_until_settled(
        lambda: str(next(count)), clock.sleep, lambda: clock.now, 0.15, 2.0
    )
    assert not settled
    assert clock.now <= 2.0
    assert len(clock.sleeps) == 13


def test_menu_titles_match_once_and_read_dots_as_an_ellipsis() -> None:
    titles = ["New", "Open…", "Save As…", "Save"]
    assert match_title(titles, "save as...") == 2
    assert match_title(titles, " Save ") == 3
    assert match_title(titles, "Sav") is None
    assert match_title(["Copy", "copy"], "Copy") is None


def test_sheets_and_dialogs_come_first() -> None:
    text = AxNode("AXTextArea", 2)
    sheet = AxNode("AXSheet", 3, children=(AxNode("AXButton", 4, title="Cancel"),))
    window = AxNode("AXWindow", 1, children=(text, sheet))
    assert modal_first(window, ()).children == (sheet, text)
    dialog = AxNode("AXWindow", 9, subrole="AXDialog")
    root = modal_first(window, (dialog,))
    assert root.role == "AXApplication"
    assert root.children[0] == dialog
    assert root.children[1].children == (sheet, text)
    assert modal_first(AxNode("AXWindow", 1, children=(text,)), ()).children == (text,)


class _Driver:
    def __init__(self) -> None:
        self.applied: list[str] = []

    def identify(self, app: str | None) -> str:
        return app or "test.editor"

    def window_key(self, app: str | None) -> int | None:
        return 1

    def resolve_open(self, app: str) -> ResolvedApp:
        return ResolvedApp(app, app)

    def read(self, app: str | None) -> Snapshot:
        popup = AxNode("AXPopUpButton", 7, title="Format", value="Rich Text")
        return Snapshot("test.editor", 2, AxNode("AXWindow", 1, children=(popup,)), False)

    def focus(self, app: str) -> str:
        return app

    def open(self, app: str, live: Callable[[], bool]) -> str:
        return app

    def restore_focus(self) -> str | None:
        return None

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        return PreparedControl(
            ActionIdentity("test.editor", "AXPopUpButton", "Format", ()),
            lambda: self.applied.append(f"{step.action}:{step.option}"),
        )

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        name = " > ".join(step.path) if step.path is not None else step.key
        role = "AXMenuItem" if step.action == "menu" else None
        return PreparedControl(
            ActionIdentity("test.editor", role, name, ()),
            lambda: self.applied.append(f"{step.action}:{name}"),
        )


class _Recording:
    def __init__(self) -> None:
        self.targets: list[ToolTarget] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.targets.append(target)
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _run(steps: list[JsonValue], look: bool) -> tuple[_Driver, _Recording, str, bool]:
    driver, gate = _Driver(), _Recording()

    async def scenario() -> tuple[str, bool]:
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, gate, None).registry()
            if look:
                await tools.call(_RUN, "desktop_look", {})
            result = await tools.call(_RUN, "desktop_act", {"steps": steps})
            return result.text, result.is_error
        finally:
            await service.close()

    text, is_error = asyncio.run(scenario())
    return driver, gate, text, is_error


def test_menu_and_key_combo_steps_reach_the_gate_and_the_driver() -> None:
    driver, gate, text, is_error = _run(
        [
            {"action": "menu", "path": ["Format", "Make Plain Text"]},
            {"action": "key_combo", "key": "cmd+return"},
            {"action": "select", "ref": "a1", "option": "Plain Text"},
        ],
        True,
    )
    assert not is_error, text
    assert driver.applied == [
        "menu:Format > Make Plain Text",
        "key_combo:cmd+return",
        "select:Plain Text",
    ]
    menu, combo, select = gate.targets[1:]
    assert (menu.action, menu.role, menu.name) == ("menu", "AXMenuItem", "Make Plain Text")
    # A key_combo is classified as a key press, so Return and Cmd+R keep their rules.
    assert (combo.action, combo.key, combo.role) == ("press", "cmd+return", None)
    assert (select.action, select.name) == ("select", "Format: Plain Text")


def test_a_menu_step_needs_a_look_first() -> None:
    driver, _, text, is_error = _run([{"action": "menu", "path": ["File", "Save"]}], False)
    assert is_error
    assert "Look at the app" in text
    assert driver.applied == []
