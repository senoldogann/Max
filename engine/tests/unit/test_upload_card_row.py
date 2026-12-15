"""Unit tests: the upload card's Files row refusals (task 327 round 5)."""

from pathlib import Path

from maxd.agent.tools.browser_files import (
    _files_row,  # pyright: ignore[reportPrivateUsage]
    _target,  # pyright: ignore[reportPrivateUsage]
    _unshowable,  # pyright: ignore[reportPrivateUsage]
)
from maxd.agent.tools.browser_upload_checks import UploadStart
from maxd.agent.tools.upload_plan import NamedFile, UploadPlan
from maxd.approvals.summary import site_origin
from maxd.browser.driver.inputs import InputFrame
from maxd.browser.view import ViewToken


def _named(name: str) -> NamedFile:
    path = Path("/downloads") / name
    return NamedFile(named=path, real=path, size=1, device=1, inode=1)


def test_a_name_the_card_would_change_asks_for_a_rename() -> None:
    """A double space does not survive the card's label cleaning, so the
    refusal is the owner's rename-or-copy step (task 327)."""
    plan = UploadPlan(browsing_files=(_named("two  spaces.txt"),), other_files=())
    refusal = _unshowable(plan)
    assert refusal is not None
    assert "rename or copy" in refusal
    assert "smaller groups" not in refusal


def test_a_joined_row_that_is_only_too_long_asks_for_smaller_groups() -> None:
    """The bug (task 327 round 5): several run-download names that
    together overflow the card's Files row told the model to ask the
    owner to rename a file. Nothing is wrong with the names; the
    refusal is the model's to split into smaller groups, no owner step."""
    names = tuple(_named(f"download-{index:02d}-{'x' * 40}.txt") for index in range(8))
    plan = UploadPlan(browsing_files=names, other_files=())
    assert len(_files_row(plan)) > 300
    refusal = _unshowable(plan)
    assert refusal is not None
    assert "smaller groups" in refusal
    assert "rename" not in refusal


def test_a_row_the_card_shows_exactly_is_not_refused() -> None:
    plan = UploadPlan(browsing_files=(_named("notes.txt"),), other_files=())
    assert _unshowable(plan) is None


def test_a_download_back_to_the_browser_folded_site_is_not_a_send() -> None:
    """review-553 finding 1: the upload rule compared the page's IDNA 2003
    origin with the download's origin, so a browser-folded spelling of the
    same site counted as another site and asked as a send."""
    file = NamedFile(
        named=Path("/downloads/statement.csv"),
        real=Path("/downloads/statement.csv"),
        size=1,
        device=7,
        inode=9,
    )
    plan = UploadPlan(browsing_files=(file,), other_files=())
    start = UploadStart(
        ViewToken(0, 0),
        None,
        Path("/downloads"),
        "https://127.0.0.1\u3164/",
        None,
        None,
        InputFrame("https://127.0.0.1\u3164/"),
        site_origin("https://127.0.0.1\u3164/"),
        True,
        {"statement.csv": ("https://127.0.0.1", 7, 9)},
        False,
        False,
    )
    target = _target(start, plan)
    assert target.action == "upload_run_file"
    assert target.url == "https://127.0.0.1"
    assert target.downloaded_from == ("https://127.0.0.1",)
