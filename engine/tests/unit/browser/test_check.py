"""Unit tests: the human check as pure logic."""

from maxd.browser.driver.check_logic import (
    Check,
    CheckBox,
    CheckOutcome,
    check_from_finding,
    checks_cleared,
    checks_passed,
    counterpart,
    decide_after,
    front_check,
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
