"""Presented items fit the stored reply, or the tool says they were not shown.

Found by dot's audit of main d7a237a5 (task 762): a page under the per-page
cap grew past the 64 KB stored reply once JSON escaped it, two pages that each
fit vanished together, and eight valid long links raised a ValidationError out
of ``present_items``, while the tools had answered "presented".
"""

import asyncio
from pathlib import Path
from typing import cast

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.page_files import PresentPage
from maxd.agent.tools.present import PresentItems
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.rich_items import PageItem, decode_items, stored_reply


def _run() -> RunContext:
    return RunContext("run-1", "full_auto", None, "fixture-chat", ConversationTaint(False))


def _page(workspace: Path, name: str, size: int) -> None:
    """A page of ``size`` bytes, mostly quotes and line breaks JSON escapes."""
    head = f"<html><head><title>{name}</title></head><body>"
    tail = "</body></html>"
    filler = ('"\n' * size)[: size - len(head) - len(tail)]
    (workspace / f"{name}.html").write_text(head + filler + tail)


def _show(run: RunContext, workspace: Path, name: str) -> ToolResult:
    tool = PresentPage(workspace)
    return asyncio.run(tool.call(run, cast(JsonObject, {"path": f"{name}.html"})))


def _stored_pages(run: RunContext) -> list[str]:
    text, items_json, schema = stored_reply("Here it is.", run.activity.items())
    assert text
    items = decode_items(items_json, schema) or []
    return [item.title for item in items if isinstance(item, PageItem)]


def test_a_page_too_big_once_stored_is_refused_not_presented(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 762), finding 2: 53,146
    bytes of rows encoded to 73,956 and only the plain title was kept."""
    _page(tmp_path, "rows", 53_146)
    run = _run()
    result = _show(run, tmp_path, "rows")
    assert result.is_error is True
    assert "rows.html" in result.text
    assert run.activity.items() == ()


def test_a_second_page_past_the_reply_budget_is_refused(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 762), finding 2: two
    accepted 33,840-byte pages both vanished from the stored reply."""
    _page(tmp_path, "first", 16_920)
    _page(tmp_path, "second", 16_920)
    run = _run()
    assert _show(run, tmp_path, "first").is_error is False
    second = _show(run, tmp_path, "second")
    assert second.is_error is True
    assert _stored_pages(run) == ["first"]


def test_every_page_said_presented_is_stored(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 762): whatever the tool
    acknowledges is what the stored reply keeps."""
    _page(tmp_path, "small", 4_000)
    run = _run()
    assert _show(run, tmp_path, "small").is_error is False
    assert _stored_pages(run) == ["small"]


def test_eight_long_links_are_refused_with_a_reason_not_raised() -> None:
    """Found by dot's audit of main d7a237a5 (task 762), finding 1: eight
    valid 1,024-character links passed the 8,192 fallback and raised."""
    url = "https://shop.example/" + "a" * (1024 - len("https://shop.example/"))
    cards = [{"title": f"Item {index}", "url": url} for index in range(8)]
    run = _run()
    result = asyncio.run(PresentItems().call(run, cast(JsonObject, {"items": cards})))
    assert result.is_error is True
    assert "fewer cards" in result.text
    assert run.activity.items() == ()


def test_cards_past_the_reply_budget_are_refused() -> None:
    """Found by dot's audit of main d7a237a5 (task 762): cards that would
    push the stored reply past its cap are refused, not dropped later."""
    url = "https://shop.example/" + "b" * 2000
    run = _run()
    results = [
        asyncio.run(
            PresentItems().call(
                run, cast(JsonObject, {"items": [{"title": "T", "url": url} for _ in range(3)]})
            )
        )
        for _ in range(6)
    ]
    assert any(result.is_error for result in results)
    presented = sum(3 for result in results if not result.is_error)
    _, items_json, schema = stored_reply("Here.", run.activity.items())
    assert len(decode_items(items_json, schema) or []) * 3 == presented
