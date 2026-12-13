"""Unit tests: the human check as pure logic, and its tab-focus steps."""

import asyncio
from typing import cast

import pytest
from playwright.async_api import Frame, Page

from maxd.browser.driver import check as check_module
from maxd.browser.driver.check_logic import (
    Check,
    CheckBox,
    CheckOutcome,
    Reading,
    check_from_finding,
    checks_cleared,
    checks_passed,
    counterpart,
    decide_after,
    front_check,
    make_outcome,
    press_point,
    render_check,
)


def _check(
    kind: str,
    role: str,
    box: CheckBox,
    text: str = "",
    state: str = "",
    cols: int = 0,
    rows: int = 0,
) -> Check:
    return Check(kind=kind, role=role, box=box, text=text, state=state, cols=cols, rows=rows)


def test_finding_to_check_applies_the_frame_offset() -> None:
    check = check_from_finding(
        {
            "kind": "recaptcha",
            "role": "checkbox",
            "box": [10, 20, 30, 40],
            "text": "I'm not a robot",
            "state": "",
            "cols": 0,
            "rows": 0,
        },
        100.0,
        200.0,
    )
    assert check is not None
    assert check.kind == "recaptcha"
    assert check.box == CheckBox(110.0, 220.0, 30.0, 40.0)
    assert check.text == "I'm not a robot"
    assert not check.passed


def test_finding_to_check_rejects_bad_findings() -> None:
    assert check_from_finding(None, 0.0, 0.0) is None
    assert check_from_finding({"role": "checkbox", "box": [0, 0, 0, 10]}, 0.0, 0.0) is None
    assert check_from_finding({"role": "checkbox", "box": [0, 0, 10, 10]}, 0.0, 0.0) is not None
    assert check_from_finding({"box": [0, 0, 10, 10]}, 0.0, 0.0) is None
    assert check_from_finding({"role": "checkbox", "box": "nope"}, 0.0, 0.0) is None


def test_front_check_prefers_a_challenge_then_hold_then_checkbox() -> None:
    box = CheckBox(0, 0, 10, 10)
    checkbox = _check("human_check", "checkbox", box)
    hold = _check("human_check", "hold", box)
    challenge = _check("recaptcha", "challenge", box, cols=3, rows=3)
    wait = _check("human_check", "wait", box)
    assert front_check((checkbox, hold, wait)) is hold
    assert front_check((checkbox, hold, challenge, wait)) is challenge
    assert front_check((checkbox, wait)) is checkbox
    assert front_check((wait,)) is wait


def test_front_check_prefers_a_widget_kind_first() -> None:
    box = CheckBox(0, 0, 10, 10)
    site = _check("human_check", "checkbox", box)
    widget = _check("recaptcha", "checkbox", box)
    assert front_check((site, widget)) is widget


def test_front_check_skips_a_passed_checkbox() -> None:
    box = CheckBox(0, 0, 10, 10)
    passed = _check("recaptcha", "checkbox", box, state="checked")
    assert front_check((passed,)) is passed
    # A page still checking stands in front of a check that already passed.
    wait = _check("human_check", "wait", box)
    assert front_check((passed, wait)) is wait


def test_front_check_leaves_a_block_for_last() -> None:
    box = CheckBox(0, 0, 10, 10)
    blocked = _check("blocked", "blocked", box)
    login = _check("login", "login", box)
    assert front_check((blocked,)) is blocked
    assert front_check((login, blocked)) is login
    front = front_check((_check("human_check", "checkbox", box), blocked))
    assert front is not None
    assert front.role == "checkbox"
    assert front_check(()) is None


def test_decide_after() -> None:
    box = CheckBox(0, 0, 10, 10)
    checkbox = _check("human_check", "checkbox", box)
    challenge = _check("recaptcha", "challenge", box, cols=3, rows=3)
    passed = _check("recaptcha", "checkbox", box, state="checked")
    assert decide_after((challenge,), False, 2) == "challenge"
    assert decide_after((passed,), False, 2) == "passed"
    assert decide_after((), False, 2) == "passed"
    assert decide_after((checkbox,), True, 2) == "unreadable"
    assert decide_after((checkbox,), False, 2) is None
    assert decide_after((checkbox,), False, 0) == "unfinished"


def test_press_point() -> None:
    assert press_point(_check("human_check", "checkbox", CheckBox(10, 20, 100, 40))) == (60.0, 40.0)
    # A widget whose inside could not be read is pressed at the checkbox's place.
    assert press_point(_check("recaptcha", "widget", CheckBox(10, 20, 300, 65))) == (40.0, 52.5)


def test_counterpart_finds_the_nearest_of_the_same_kind_and_role() -> None:
    front = _check("recaptcha", "checkbox", CheckBox(100, 100, 30, 30))
    near = _check("recaptcha", "checkbox", CheckBox(102, 101, 30, 30))
    far = _check("recaptcha", "checkbox", CheckBox(500, 500, 30, 30))
    other = _check("hcaptcha", "checkbox", CheckBox(101, 100, 30, 30))
    assert counterpart((far, near, other), front) is near
    assert counterpart((other,), front) is None
    assert counterpart((), front) is None


def test_box_clipped() -> None:
    assert CheckBox(10, 10, 100, 50).clipped(1280, 800) == CheckBox(10, 10, 100, 50)
    assert CheckBox(-10, -5, 100, 50).clipped(1280, 800) == CheckBox(0, 0, 90, 45)
    assert CheckBox(2000, 2000, 100, 50).clipped(1280, 800) is None


def test_render_check() -> None:
    outcome = CheckOutcome(
        "passed",
        "human_check",
        "checkbox",
        CheckBox(10, 20, 100, 40),
        "I'm not a robot",
        1.2,
        ("pressed the check at 60,40",),
        "it cleared",
    )
    text = render_check(outcome)
    assert text.startswith("passed:")
    assert "pressed the check at 60,40" in text
    assert "Look again" in text

    challenge = CheckOutcome(
        "challenge",
        "recaptcha",
        "challenge",
        CheckBox(10, 20, 300, 300),
        "Select all the images",
        0.5,
        (),
        "",
        3,
        3,
        CheckBox(10, 330, 80, 30),
    )
    text = render_check(challenge)
    assert text.startswith("challenge:")
    assert "3x3 tiles" in text
    assert "box=10,330 80x30" in text

    assert render_check(CheckOutcome("none", "", "", None, "", 0.1)).startswith("none:")
    assert render_check(CheckOutcome("unreadable", "", "", None, "", 0.1)).startswith("unreadable:")
    unfinished = CheckOutcome(
        "unfinished",
        "human_check",
        "checkbox",
        CheckBox(10, 20, 100, 40),
        "I'm not a robot",
        3.0,
        (),
        "it did not clear",
    )
    assert render_check(unfinished).startswith("unfinished:")
    assert "The tab is left open" in render_check(unfinished)


def test_checks_passed_and_cleared() -> None:
    box = CheckBox(0, 0, 10, 10)
    assert checks_passed((_check("recaptcha", "checkbox", box, state="checked"),))
    assert not checks_passed((_check("human_check", "checkbox", box),))
    assert checks_cleared(())
    assert checks_cleared((_check("recaptcha", "checkbox", box, state="checked"),))
    assert not checks_cleared((_check("human_check", "checkbox", box),))
    assert not checks_cleared((_check("blocked", "blocked", box),))


def test_check_fronts_its_tab_before_each_step(monkeypatch: pytest.MonkeyPatch) -> None:
    """Task 219: another run's new tab can push this tab to the
    background, so the checking tab is fronted before the first read,
    before each attempt's confirm read, and before the press itself."""
    order: list[str] = []
    front = _check("human_check", "checkbox", CheckBox(0, 0, 10, 10))
    reading = Reading({}, (front,))

    class FakeMouse:
        async def click(self, x: float, y: float) -> None:
            order.append("click")

    class FakePage:
        mouse = FakeMouse()

        async def bring_to_front(self) -> None:
            order.append("front")

    async def fake_find(page: Page, watched: set[Frame], deadline: float | None = None) -> Reading:
        order.append("find")
        return reading

    async def fake_entry(
        page: Page,
        first: Reading,
        started: float,
        timeout_s: float,
        authorized: tuple[str, str] | None,
    ) -> tuple[CheckOutcome | None, Check | None]:
        order.append("entry")
        return (None, front)

    async def fake_confirm(
        page: Page, front_check: Check, watched: set[Frame], deadline: float
    ) -> tuple[check_module._Press | None, Reading, str]:  # pyright: ignore[reportPrivateUsage]
        order.append("confirm")
        return (check_module._Press(front, (5.0, 5.0)), reading, "")  # pyright: ignore[reportPrivateUsage]

    async def fake_poll(page: Page, until: float, watched: set[Frame]) -> Reading:
        return reading

    async def fake_read_after(
        page: Page,
        check: Check,
        after: Reading,
        started: float,
        did: tuple[str, ...],
        attempts: int,
        attempts_left: int,
        cleared_note: str,
        why: str,
    ) -> CheckOutcome:
        return make_outcome("passed", check, 0.1, did, cleared_note, attempts=attempts)

    monkeypatch.setattr(check_module, "find_checks", fake_find)
    monkeypatch.setattr(check_module, "entry", fake_entry)
    monkeypatch.setattr(check_module, "_confirm_press", fake_confirm)
    monkeypatch.setattr(check_module, "poll_checks", fake_poll)
    monkeypatch.setattr(check_module, "read_after", fake_read_after)

    outcome = asyncio.run(
        check_module.pass_human_check(
            cast(Page, FakePage()), 5.0, ("human_check", "checkbox"), None
        )
    )
    assert outcome.result == "passed"
    assert order == ["front", "find", "entry", "front", "confirm", "front", "click"]
