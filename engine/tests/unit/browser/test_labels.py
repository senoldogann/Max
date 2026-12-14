"""Ref marks on the model's screenshot (task 559, ported from Dot's labels).

Placement is a pure function of the snapshot lines: interactive elements in
the viewport, in snapshot order, at most MARK_CAP.
"""

from maxd.browser.labels import MARK_CAP, mark_placements, overlay_script
from maxd.browser.snapshot import parse_snapshot


def _marks(snapshot: str, width: int = 1280, height: int = 800) -> list[tuple[str, float, float]]:
    return [
        (mark.ref, mark.x, mark.y)
        for mark in mark_placements(parse_snapshot(snapshot), width, height)
    ]


def test_interactive_elements_in_the_viewport_are_marked_in_order() -> None:
    snapshot = (
        '- heading "News" [ref=e1] [box=10,10,200,30]\n'
        '- button "Save" [ref=e2] [box=10,50,80,32]\n'
        '- link "More" [ref=e3] [box=100,50,60,20]\n'
        '- textbox "Name" [ref=e4] [box=10,100,200,32]'
    )
    assert _marks(snapshot) == [("e2", 10.0, 50.0), ("e3", 100.0, 50.0), ("e4", 10.0, 100.0)]


def test_elements_outside_the_viewport_or_without_a_box_are_skipped() -> None:
    snapshot = (
        '- button "Below" [ref=e1] [box=10,900,80,32]\n'
        '- button "Left" [ref=e2] [box=-200,10,80,32]\n'
        '- button "No box" [ref=e3]\n'
        '- button "Flat" [ref=e4] [box=10,10,0,32]\n'
        '- button "Here" [ref=e5] [box=10,10,80,32]'
    )
    assert _marks(snapshot) == [("e5", 10.0, 10.0)]


def test_at_most_mark_cap_elements_are_marked() -> None:
    snapshot = "\n".join(
        f'- button "B{index}" [ref=e{index}] [box=10,{index * 10},80,9]'
        for index in range(MARK_CAP + 15)
    )
    marks = _marks(snapshot)
    assert len(marks) == MARK_CAP
    assert marks[0][0] == "e0"
    assert marks[-1][0] == f"e{MARK_CAP - 1}"


def test_a_duplicate_ref_is_marked_once() -> None:
    snapshot = (
        '- button "Save" [ref=e2] [box=10,50,80,32]\n'
        '- button "Save again" [ref=e2] [box=10,100,80,32]'
    )
    assert _marks(snapshot) == [("e2", 10.0, 50.0)]


def test_a_line_inside_an_iframe_is_placed_from_where_the_frame_stands() -> None:
    snapshot = (
        '- iframe [ref=e1] [box=300,200,400,300]:\n  - button "Inside" [ref=e2] [box=10,20,80,32]'
    )
    assert _marks(snapshot) == [("e2", 310.0, 220.0)]


def test_no_viewport_means_no_marks() -> None:
    assert _marks('- button "Save" [ref=e2] [box=10,50,80,32]', width=0) == []


def test_the_overlay_script_carries_refs_as_text_not_html() -> None:
    marks = mark_placements(parse_snapshot('- button "Save" [ref=e2] [box=10,50,80,32]'), 1280, 800)
    script = overlay_script(marks)
    assert "textContent" in script
    assert '"ref":"e2"' in script
    assert "max-ref-marks" in script
