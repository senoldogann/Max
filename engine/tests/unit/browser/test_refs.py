"""Unit tests for the snapshot ref table parser."""

from maxd.browser.driver import ElementRef, parse_snapshot_refs

RAW = """- generic [ref=e1] [box=0,0,1280,800]:
  - textbox "Name" [ref=e2] [box=10,10,200,24]
  - button "Go \\"now\\"" [ref=e3] [box=10,40,60,24] [cursor=pointer]
  - text [ref=e4]: Hello
  - iframe [ref=f1e5]:
    - button "Inner" [ref=f1e6]
"""


def test_parse_snapshot_refs() -> None:
    assert parse_snapshot_refs(RAW) == {
        "e1": ElementRef(role="generic", name=""),
        "e2": ElementRef(role="textbox", name="Name"),
        "e3": ElementRef(role="button", name='Go "now"'),
        "e4": ElementRef(role="text", name=""),
        "f1e5": ElementRef(role="iframe", name=""),
        "f1e6": ElementRef(role="button", name="Inner"),
    }
