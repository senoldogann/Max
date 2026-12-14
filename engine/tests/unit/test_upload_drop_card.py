"""Unit tests: the upload card of a drop on a drop zone (task 504).

A drop is the same gate call and the same files card as an upload, plus a
Control row naming the zone, because the owner must see where the files go.
"""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.presentation import approval_presentation


def _rows(target: ToolTarget) -> dict[str, str]:
    card = approval_presentation("browser_upload", "send", target)
    return {detail.label: detail.value for detail in card.details}


def test_a_drop_card_reads_drop_and_names_the_zone() -> None:
    rows = _rows(
        ToolTarget(
            "https://files.example/upload",
            "upload",
            "button",
            "/Users/owner/Documents/notes.txt (17 bytes)",
            drop_target='button "Drop files here"',
        )
    )
    assert rows == {
        "Site": "https://files.example",
        "Action": "drop",
        "Control": 'button "Drop files here"',
        "Files": "/Users/owner/Documents/notes.txt (17 bytes)",
        "Category": "Send",
    }


def test_an_upload_card_keeps_its_rows_and_says_upload() -> None:
    rows = _rows(
        ToolTarget(
            "https://files.example/upload",
            "upload",
            "file input",
            "/Users/owner/Documents/notes.txt (17 bytes)",
        )
    )
    assert "Control" not in rows
    assert rows["Action"] == "upload"
    assert rows["Files"] == "/Users/owner/Documents/notes.txt (17 bytes)"


def test_a_run_file_drop_card_says_send_too() -> None:
    """A file the run downloaded goes without asking, so it never asks the
    card; the gate's own rule is unchanged, and a drop of any other file
    reaches it as ``upload`` with the zone named (see test in integration)."""
    rows = _rows(
        ToolTarget(
            "https://files.example/upload",
            "upload",
            "generic",
            "notes.txt",
            drop_target='generic "Drop files here"',
        )
    )
    assert rows["Action"] == "drop"
    assert rows["Control"] == 'generic "Drop files here"'


def test_a_cross_site_drop_card_names_zone_and_origin() -> None:
    """Task 398 on the drop path (task 504): a download dropped on
    another site's zone asks as a send, and the card names both the
    zone and where the file came from."""
    rows = _rows(
        ToolTarget(
            "https://other.example/upload",
            "upload",
            "generic",
            "statement.csv",
            drop_target='generic "Drop files here"',
            downloaded_from=("https://bank.example",),
        )
    )
    assert rows["Site"] == "https://other.example"
    assert rows["Downloaded from"] == "https://bank.example"
    assert rows["Action"] == "drop"
    assert rows["Control"] == 'generic "Drop files here"'
