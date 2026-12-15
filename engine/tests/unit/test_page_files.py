"""A workspace page shown whole (task 559, ported from Dot's page_files):
its named files written in, sandboxed, and nothing outside the workspace
ever read.
"""

import asyncio
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.page_files import PAGE_CSP, PageRefused, PresentPage, build_page
from maxd.agent.tools.registry import JsonObject
from maxd.rich_items import PageItem


def _workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "style.css").write_text("body { color: red; background: url(dot.png); }")
    (workspace / "app.js").write_text("document.title = 'hi';")
    (workspace / "dot.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (workspace / "index.html").write_text(
        "<html><head><title>Report</title>"
        '<link rel="stylesheet" href="style.css">'
        '<script src="app.js"></script></head>'
        '<body><img src="dot.png"><iframe src="inner.html"></iframe></body></html>'
    )
    return workspace


def test_the_page_is_shown_whole_with_its_files_written_in(tmp_path: Path) -> None:
    page = build_page(_workspace(tmp_path), "index.html")
    assert page.title == "Report"
    assert "<style>body { color: red;" in page.html
    assert "document.title = 'hi';" in page.html
    assert "data:image/png;base64," in page.html
    assert 'href="style.css"' not in page.html
    assert 'src="app.js"' not in page.html
    assert sorted(page.written) == ["app.js", "dot.png", "style.css"]
    # The css url(...) picture is written in too, from beside the sheet.
    assert page.html.count("data:image/png;base64,") == 2
    # A frame loads nothing in the sandbox and is named, not written in.
    assert page.framed == ["inner.html"]


def test_the_shown_page_is_sandboxed(tmp_path: Path) -> None:
    page = build_page(_workspace(tmp_path), "index.html")
    assert f'content="{PAGE_CSP}"' in page.html
    assert "default-src 'none'" in PAGE_CSP


def test_a_page_outside_the_workspace_is_refused(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    (tmp_path / "outside.html").write_text("<html><body>secret</body></html>")
    with pytest.raises(PageRefused, match="outside"):
        build_page(workspace, "../outside.html")
    with pytest.raises(PageRefused, match="outside"):
        build_page(workspace, str(tmp_path / "outside.html"))


def test_a_link_out_of_the_workspace_is_refused(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    (tmp_path / "outside.html").write_text("<html><body>secret</body></html>")
    (workspace / "linked.html").symlink_to(tmp_path / "outside.html")
    with pytest.raises(PageRefused, match="outside"):
        build_page(workspace, "linked.html")


def test_a_named_file_outside_the_workspace_is_left_out_never_read(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    (tmp_path / "secret.png").write_bytes(b"secret-bytes")
    (workspace / "page.html").write_text(
        '<html><head><title>P</title></head><body><img src="../secret.png">'
        '<img src="missing.png"></body></html>'
    )
    page = build_page(workspace, "page.html")
    assert "secret" not in page.html
    assert page.left_out == ["../secret.png", "missing.png"]
    assert page.written == []


def test_an_oversized_page_is_refused_with_its_size(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    (workspace / "big.html").write_text("<html><body>" + "x" * 60_000 + "</body></html>")
    with pytest.raises(PageRefused, match="at most"):
        build_page(workspace, "big.html")


def test_present_page_puts_one_page_item_on_the_run(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    run = RunContext("run-1", "full_auto", None, "chat-1", ConversationTaint(False))
    tool = PresentPage(workspace)
    result = asyncio.run(tool.call(run, cast(JsonObject, {"path": "index.html"})))
    assert result.is_error is False
    assert 'Page "Report" presented.' in result.text
    items = run.activity.items()
    assert len(items) == 1
    assert isinstance(items[0], PageItem)
    assert items[0].title == "Report"
    assert PAGE_CSP in items[0].html


def test_present_page_refuses_a_path_outside_the_workspace(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    run = RunContext("run-1", "full_auto", None, "chat-1", ConversationTaint(False))
    result = asyncio.run(
        PresentPage(workspace).call(run, cast(JsonObject, {"path": "/etc/passwd"}))
    )
    assert result.is_error is True
    assert "outside" in result.text
    assert run.activity.items() == ()
