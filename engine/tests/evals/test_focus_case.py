"""Focus eval case, scripted tier over the fake Mac (task 355)."""

from pathlib import Path

import pytest

from maxd.desktop.background import StepInput
from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import Snapshot
from maxd.desktop.view import AxNode
from support.evals.focus import FOCUS_FAILURE, focus_verdict
from support.fake_mac import FakeApp, FakeMac, NoWindowAX


def test_same_front_app_passes_the_focus_case() -> None:
    verdict = focus_verdict("test.owner", "test.owner")
    assert verdict.passed
    assert "test.owner" in verdict.reason


def test_a_changed_front_app_fails_the_focus_case() -> None:
    verdict = focus_verdict("test.owner", "test.editor")
    assert not verdict.passed
    assert "test.owner" in verdict.reason and "test.editor" in verdict.reason
    assert not focus_verdict(None, "test.owner").passed
    assert FOCUS_FAILURE.startswith("task 138")


def test_a_background_click_keeps_the_owner_front_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Scripted tier: a desktop task that needs no front leaves FakeMac's front alone."""
    editor = FakeApp("test.editor", 7)
    owner = FakeApp("test.owner", 9)
    mac = FakeMac([editor, owner], owner)
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(driver, "_interfaces", lambda: (NoWindowAX(), None, None, mac, mac))
    monkeypatch.setattr(driver, "_pid", 7)
    node = AxNode("AXButton", 42, title="Send")
    monkeypatch.setattr(driver, "_elements", {42: (object(), node)})

    def guard(*_args: object, **_kwargs: object) -> AxNode:
        return node

    def app_element(*_args: object) -> object:
        return object()

    def no_settle(*_args: object) -> None:
        return None

    def dispatch(_ctx: StepInput) -> str:
        return "Path: pid (test)"

    monkeypatch.setattr("maxd.desktop.mac.guard_control", guard)
    monkeypatch.setattr("maxd.desktop.mac.app_element", app_element)
    monkeypatch.setattr("maxd.desktop.mac.settle", no_settle)
    monkeypatch.setattr(driver.paths, "dispatch", dispatch)

    before = mac.frontmost_app()
    assert before is not None
    prepared = driver.prepare(
        Snapshot("test.editor", 7, node, False), 42, Step(action="click", ref="a1"), lambda: True
    )
    prepared.act()
    after = mac.frontmost_app()
    assert after is not None
    verdict = focus_verdict(before.bundle_id, after.bundle_id)
    assert verdict.passed, verdict.reason
    assert editor.activated == 0
    assert owner.activated == 0
