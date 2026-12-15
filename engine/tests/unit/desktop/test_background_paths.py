"""Unit tests: cua / real-away / pid dispatch with fakes (task 609).

A background step takes neither the owner's pointer nor focus through
cua-driver, takes the real pointer only while the owner is away, and
otherwise posts to the pid as before. Guards run before any dispatch.
"""

from pathlib import Path

import pytest

from maxd.desktop.background import config_from_env
from maxd.desktop.cua import Arguments, CuaResult, DriverRefused, NoDriver
from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, DesktopRefusal, Snapshot
from maxd.desktop.view import AxNode, Frame
from support.fake_mac import FakeApp, FakeEvents, FakeMac


class _Presence:
    def __init__(self, away: bool) -> None:
        self.away_now = away
        self.notes: list[tuple[float, float]] = []

    def away(self) -> bool:
        return self.away_now

    def note_own_input(self, began: float, ended: float) -> None:
        self.notes.append((began, ended))


class _Cua:
    alive = True

    def __init__(self, refuse: dict[str, str] | None = None, refuse_after: int = 0) -> None:
        self.calls: list[tuple[str, Arguments]] = []
        self.refuse = refuse or {}
        self.refuse_after = refuse_after
        self._sent: dict[str, int] = {}

    def call(self, tool: str, arguments: Arguments) -> CuaResult:
        self.calls.append((tool, arguments))
        if tool in self.refuse and self._sent.get(tool, 0) >= self.refuse_after:
            raise DriverRefused(f"refused {tool}", self.refuse[tool])
        self._sent[tool] = self._sent.get(tool, 0) + 1
        structured: dict[str, object] = {}
        if tool == "get_window_state":
            structured = {
                "window_bounds": {"x": 0, "y": 0, "width": 800, "height": 600},
                "screenshot_width": 800,
            }
        return CuaResult("", False, None, "confirmed", None, structured)


class _AX:
    """AX where press/type fall back to events unless told to handle them."""

    def __init__(self, element: object, press: int = -25206, typing: int = -25208) -> None:
        self.element, self.press, self.typing = element, press, typing
        self.root, self.window = object(), object()

    def AXUIElementCreateApplication(self, pid: int) -> object:
        return self.root

    def AXUIElementCreateSystemWide(self) -> object:
        return object()

    def AXUIElementSetMessagingTimeout(self, element: object, timeout: float) -> int:
        return 0

    def AXUIElementCopyAttributeValue(
        self, element: object, name: str, out: None
    ) -> tuple[int, object]:
        values = {"AXFocusedUIElement": self.element, "AXFocusedWindow": self.window}
        return 0, values.get(name)

    def AXUIElementCopyElementAtPosition(
        self, element: object, x: float, y: float, out: None
    ) -> tuple[int, object]:
        return 0, self.element

    def AXUIElementPerformAction(self, element: object, action: str) -> int:
        return self.press

    def AXUIElementSetAttributeValue(
        self, element: object, attribute: str, value: str | bool
    ) -> int:
        return self.typing if attribute == "AXSelectedText" else 0


class _PathsDesk:
    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        *,
        front: str = "test.other",
        cua_state: _Cua | NoDriver | None = None,
        away: bool = False,
        node: AxNode | None = None,
        bundle: str = "test.editor",
        press: int = -25206,
        typing: int = -25208,
    ) -> None:
        self.editor = FakeApp(bundle, 7)
        self.other = FakeApp("test.other", 9)
        self.max_app = FakeApp("dev.senoldogan.max", 5)
        fronts = {"test.other": self.other, "dev.senoldogan.max": self.max_app}
        self.mac = FakeMac([self.editor, self.other, self.max_app], fronts[front])
        self.events = FakeEvents()
        self.element = object()
        self.node = node or AxNode(
            "AXButton", 42, title="Send", frame=Frame(100, 100, 50, 20),
            actions=("AXPress",),
        )  # fmt: skip
        self.presence = _Presence(away)
        self.driver = MacDriver(tmp_path)
        ax = _AX(self.element, press, typing)
        monkeypatch.setattr(
            self.driver, "_interfaces", lambda: (ax, self.events, None, self.mac, self.mac)
        )
        monkeypatch.setattr(self.driver, "_pid", 7)
        monkeypatch.setattr(self.driver, "_elements", {42: (self.element, self.node)})

        def guard(*args: object) -> AxNode:
            return self.node

        def noop(*args: object) -> None:
            return None

        monkeypatch.setattr("maxd.desktop.mac.guard_control", guard)
        monkeypatch.setattr("maxd.desktop.mac.guard_app_input", noop)
        monkeypatch.setattr("maxd.desktop.mac.settle", noop)
        monkeypatch.setattr("maxd.desktop.mac.FOCUS_SETTLE_SECONDS", 0.05)
        monkeypatch.setattr("maxd.desktop.launch.FOCUS_POLL_SECONDS", 0.005)
        self.driver.paths.presence = self.presence
        self.driver.paths.clock = lambda: 100.0
        if cua_state is not None:
            self.driver.paths.cua_state = cua_state
        self.bundle = bundle

    def act(self, step: Step) -> str | None:
        snapshot = Snapshot(self.bundle, 7, self.node, False)
        if step.action in {"menu", "key_combo"}:
            prepared = self.driver.prepare_app(snapshot, step, lambda: True)
        else:
            prepared = self.driver.prepare(snapshot, 42, step, lambda: True)
        return prepared.act()


def test_cua_click_takes_no_focus_even_while_max_is_front(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = _Cua()
    desk = _PathsDesk(monkeypatch, tmp_path, front="dev.senoldogan.max", cua_state=cua, away=False)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: cua")
    assert [tool for tool, _ in cua.calls] == ["get_window_state", "click"]
    assert cua.calls[1][1]["x"] == 125 and cua.calls[1][1]["y"] == 110
    assert desk.editor.activated == 0
    assert desk.events.pid_posts == [] and desk.events.hid_posts == []
    assert desk.driver.restore_focus() is None


def test_ax_press_success_notes_ax_and_never_reaches_cua(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = _Cua()
    desk = _PathsDesk(monkeypatch, tmp_path, cua_state=cua, press=0)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: ax")
    assert cua.calls == []
    assert desk.editor.activated == 0


def test_real_pointer_only_while_owner_away_and_pointer_put_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _PathsDesk(
        monkeypatch, tmp_path, cua_state=NoDriver("cua-driver is not installed"), away=True
    )
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: real")
    assert "not installed" in note
    assert desk.editor.activated == 1  # brought forward for the real click
    assert len(desk.events.hid_posts) == 2
    assert desk.events.pid_posts == []
    assert desk.events.warps == [(10.0, 20.0)]
    assert desk.presence.notes == [(100.0, 100.0)]
    assert desk.driver.restore_focus() == "test.other"


def test_owner_present_without_cua_uses_pid_and_activates_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _PathsDesk(
        monkeypatch, tmp_path, cua_state=NoDriver("cua-driver is not installed"), away=False
    )
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "owner present" in note
    assert [pid for pid, _ in desk.events.pid_posts] == [7, 7]
    assert desk.events.hid_posts == []
    assert desk.editor.activated == 0


def test_owner_returning_mid_batch_lets_go_of_the_real_pointer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _PathsDesk(monkeypatch, tmp_path, cua_state=NoDriver("no driver"), away=True)
    first = desk.act(Step(action="click", ref="a1"))
    desk.presence.away_now = False
    second = desk.act(Step(action="click", ref="a1"))
    assert first is not None and first.startswith("Path: real")
    assert second is not None and second.startswith("Path: pid")
    assert len(desk.events.hid_posts) == 2
    assert len(desk.events.pid_posts) == 2


def test_refused_app_is_refused_before_any_dispatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = _Cua()
    desk = _PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=True, bundle="com.apple.Passwords")
    with pytest.raises(DesktopRefusal):
        desk.act(Step(action="click", ref="a1"))
    assert cua.calls == []
    assert desk.events.hid_posts == [] and desk.events.pid_posts == []


def test_driver_refused_falls_back_and_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = _Cua(refuse={"click": "same_pid_keyboard_ambiguity"})
    desk = _PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=False)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "cua-driver refused: same_pid_keyboard_ambiguity" in note
    assert len(desk.events.pid_posts) == 2

    cua = _Cua(refuse={"click": "ambiguous"})
    desk = _PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=True)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: real")
    assert "cua-driver refused: ambiguous" in note
    assert len(desk.events.hid_posts) == 2


def test_cua_type_chunks_and_partial_refusal_never_falls_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    node = AxNode("AXTextArea", 42, frame=Frame(0, 0, 100, 50))
    cua = _Cua()
    desk = _PathsDesk(monkeypatch, tmp_path, cua_state=cua, node=node)
    note = desk.act(Step(action="type", ref="a1", text="x" * 250))
    assert note is not None and note.startswith("Path: cua")
    assert [len(str(args["text"])) for _, args in cua.calls] == [100, 100, 50]

    cua = _Cua(refuse={"type_text": "ambiguous"}, refuse_after=1)
    desk = _PathsDesk(monkeypatch, tmp_path, cua_state=cua, node=node, away=True)
    with pytest.raises(DesktopError, match="typed 100 of 150"):
        desk.act(Step(action="type", ref="a1", text="y" * 150))
    assert desk.events.hid_posts == [] and desk.events.pid_posts == []


def test_cua_scroll_and_key_combo_and_inexpressible_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = _Cua()
    desk = _PathsDesk(monkeypatch, tmp_path, cua_state=cua)
    note = desk.act(Step(action="scroll", ref="a1", delta=-200))
    assert note is not None and note.startswith("Path: cua")
    scroll = cua.calls[-1][1]
    assert scroll["direction"] == "down" and scroll["amount"] == 10

    note = desk.act(Step(action="key_combo", key="cmd+s"))
    assert note is not None and note.startswith("Path: cua")
    assert cua.calls[-1][0] == "press_key"
    assert cua.calls[-1][1]["key"] == "s"
    assert cua.calls[-1][1]["modifiers"] == ["cmd"]

    calls_before = len(cua.calls)
    note = desk.act(Step(action="key_combo", key="cmd+="))
    assert note is not None and note.startswith("Path: pid")
    assert "not named by cua-driver" in note
    assert len(cua.calls) == calls_before
    assert len(desk.events.pid_posts) == 2


def test_background_env_config_is_validated_by_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = config_from_env({})
    assert config.away_after_s == 600 and config.mode == "auto"
    config = config_from_env(
        {
            "MAX_DESKTOP_AWAY_AFTER_SECONDS": "0",
            "MAX_DESKTOP_BACKGROUND_DRIVER": "off",
            "MAX_DESKTOP_CUA_DRIVER_PATH": "/tmp/cua-driver",
        }
    )
    assert config.away_after_s == 0 and config.mode == "off"
    for env, name in [
        ({"MAX_DESKTOP_AWAY_AFTER_SECONDS": "-1"}, "MAX_DESKTOP_AWAY_AFTER_SECONDS"),
        ({"MAX_DESKTOP_AWAY_AFTER_SECONDS": "soon"}, "MAX_DESKTOP_AWAY_AFTER_SECONDS"),
        ({"MAX_DESKTOP_BACKGROUND_DRIVER": "sometimes"}, "MAX_DESKTOP_BACKGROUND_DRIVER"),
        ({"MAX_DESKTOP_CUA_DRIVER_PATH": " "}, "MAX_DESKTOP_CUA_DRIVER_PATH"),
    ]:
        with pytest.raises(DesktopError, match=name):
            config_from_env(env)
    monkeypatch.setenv("MAX_DESKTOP_BACKGROUND_DRIVER", "sometimes")
    with pytest.raises(DesktopError, match="MAX_DESKTOP_BACKGROUND_DRIVER"):
        MacDriver(tmp_path)


def test_background_driver_off_never_resolves_cua(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("MAX_DESKTOP_BACKGROUND_DRIVER", "off")
    desk = _PathsDesk(monkeypatch, tmp_path, away=False)

    def resolver() -> NoDriver:
        raise AssertionError("off must not resolve the driver")

    desk.driver.paths.resolver = resolver
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "background driver off" in note


def test_no_driver_answer_is_rechecked_after_a_minute(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _PathsDesk(monkeypatch, tmp_path, away=False)
    answers: list[NoDriver] = [NoDriver("not installed"), NoDriver("still not")]
    desk.driver.paths.resolver = lambda: answers.pop(0)
    now = [100.0]
    desk.driver.paths.clock = lambda: now[0]
    first = desk.act(Step(action="click", ref="a1"))
    now[0] = 130.0
    second = desk.act(Step(action="click", ref="a1"))
    now[0] = 200.0
    third = desk.act(Step(action="click", ref="a1"))
    assert first is not None and "not installed" in first
    assert second is not None and "not installed" in second
    assert third is not None and "still not" in third


def test_inexpressible_key_uses_real_pointer_while_owner_away(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = _Cua()
    desk = _PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=True)
    note = desk.act(Step(action="key_combo", key="cmd+="))
    assert note is not None and note.startswith("Path: real")
    assert "not named by cua-driver" in note
    assert cua.calls == []
    assert len(desk.events.hid_posts) == 2
    assert desk.events.pid_posts == []


def test_no_on_screen_window_falls_back_without_sending(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = _Cua()
    desk = _PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=False)
    desk.mac.window_frames[7] = None
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "cua-driver refused: no_on_screen_window" in note
    assert cua.calls == []
    assert len(desk.events.pid_posts) == 2


class _ReturningPresence(_Presence):
    """Away at the step boundary, back by the time the target is front."""

    def __init__(self) -> None:
        super().__init__(True)
        self.reads = 0

    def away(self) -> bool:
        self.reads += 1
        return self.reads == 1


def test_owner_returning_while_target_comes_forward_keeps_pointer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _PathsDesk(
        monkeypatch, tmp_path, cua_state=NoDriver("cua-driver is not installed"), away=True
    )
    desk.driver.paths.presence = _ReturningPresence()
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "owner returned" in note
    assert desk.events.hid_posts == []
    assert len(desk.events.pid_posts) == 2


def test_real_typing_stops_when_front_app_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    node = AxNode("AXTextArea", 42, frame=Frame(0, 0, 100, 50))
    desk = _PathsDesk(
        monkeypatch,
        tmp_path,
        cua_state=NoDriver("cua-driver is not installed"),
        away=True,
        node=node,
    )
    original_post = desk.events.CGEventPost

    def post_and_switch(tap: int, event: object) -> None:
        original_post(tap, event)
        if len(desk.events.hid_posts) == 2:  # first chunk is in; owner switches app
            desk.mac.switch_front(desk.other)

    monkeypatch.setattr(desk.events, "CGEventPost", post_and_switch)
    with pytest.raises(DesktopError, match="front app changed while typing"):
        desk.act(Step(action="type", ref="a1", text="x" * 60))
    assert len(desk.events.hid_posts) == 2
