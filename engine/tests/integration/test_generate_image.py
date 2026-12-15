"""Integration tests: generate_image draws in an isolated page and attaches the PNG (task 331).

Bundled Chromium, headless, as the browser tests run it. The page may load
nothing: a local server stands by to prove that no request reaches it.
"""

import asyncio
import struct
import threading
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar, cast

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.generate_image import GenerateImage
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.attachments.image import image_size
from maxd.attachments.limits import MAX_PER_MESSAGE
from maxd.browser.drawing import (
    PREVIEW_EDGE,
    Drawing,
    DrawingError,
    DrawingRenderer,
    html_document,
)
from maxd.providers.base import Done
from maxd.store import ConversationStore, RunStore, connect, initialize_database
from maxd.store.attachments import AttachmentStore, AttachmentUnavailable, unclaimed_rows
from maxd.store.chat_queue import finish_chat_message
from maxd.store.drawn_images import DRAWN_NAME, DrawnImageStore
from maxd.store.runs import Run

_RED_SVG = '<svg viewBox="0 0 10 10"><rect width="10" height="10" fill="#ff0000"/></svg>'


def _first_pixel(png: bytes) -> tuple[int, int, int]:
    """The top-left pixel's colour: unfiltered whatever the filter, as nothing is above or left."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    at, data = 8, b""
    while at < len(png):
        length = struct.unpack(">I", png[at : at + 4])[0]
        kind = png[at + 4 : at + 8]
        if kind == b"IDAT":
            data += png[at + 8 : at + 8 + length]
        at += 12 + length
    raw = zlib.decompress(data)
    return raw[1], raw[2], raw[3]


def _size(png: bytes) -> tuple[int, int]:
    width, height = struct.unpack(">II", png[16:24])
    return width, height


def _render(drawing: Drawing) -> bytes:
    return asyncio.run(DrawingRenderer(None).render(drawing)).png


def test_an_svg_renders_to_a_png_of_the_asked_size() -> None:
    wide = '<svg viewBox="0 0 12 8"><rect width="12" height="8" fill="#ff0000"/></svg>'
    png = _render(Drawing("svg", wide, 120, 80))
    assert _size(png) == (120, 80)
    assert _first_pixel(png) == (255, 0, 0)


def test_an_svg_without_its_namespace_still_draws() -> None:
    png = _render(Drawing("svg", _RED_SVG.replace("<svg ", "<svg  "), 32, 32))
    assert _first_pixel(png) == (255, 0, 0)


def test_broken_svg_and_html_that_is_not_svg_are_refused() -> None:
    with pytest.raises(DrawingError):
        _render(Drawing("svg", "<svg><rect", 32, 32))
    with pytest.raises(DrawingError):
        _render(Drawing("svg", "<p>not a picture</p>", 32, 32))


class _Watcher(BaseHTTPRequestHandler):
    asked: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        _Watcher.asked.append(self.path)
        self.send_response(200)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return None


@pytest.fixture
def watcher() -> Iterator[str]:
    _Watcher.asked.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Watcher)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = cast(tuple[str, int], server.server_address)
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_canvas_page_draws_and_reaches_nothing(watcher: str) -> None:
    page = (
        f'<img src="{watcher}/img.png"><link rel="stylesheet" href="{watcher}/a.css">'
        '<canvas id="c" width="64" height="64" style="position:fixed;left:0;top:0"></canvas>'
        "<script>"
        "const x = document.getElementById('c').getContext('2d');"
        "x.fillStyle = '#0000ff'; x.fillRect(0, 0, 64, 64);"
        f"fetch('{watcher}/fetch').catch(() => {{}});"
        "fetch('file:///etc/hostname').catch(() => {});"
        f"new Image().src = '{watcher}/beacon';"
        "</script>"
    )
    png = _render(Drawing("html", page, 64, 64))
    assert _size(png) == (64, 64)
    assert _first_pixel(png) == (0, 0, 255)
    assert _Watcher.asked == []


def test_an_html_policy_cannot_be_dodged_by_a_doctype_or_a_head() -> None:
    document = html_document(
        Drawing("html", "<!DOCTYPE html><html><head><script>1</script></head></html>", 8, 8)
    )
    assert document.startswith('<!doctype html><meta http-equiv="Content-Security-Policy"')
    assert document.count("<!DOCTYPE") == 0


def _chat(tmp_path: Path) -> tuple[Path, Run]:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    conversation = ConversationStore(database).create_conversation("draw")
    return database, RunStore(database).create_run(conversation.id)


def _draw(tool: GenerateImage, run: Run, arguments: JsonObject) -> ToolResult:
    context = RunContext(
        run.id, "full_auto", None, run.require_conversation_id(), ConversationTaint(False)
    )
    return asyncio.run(tool.draw(context, arguments))


def _tool(database: Path, root: Path) -> GenerateImage:
    return GenerateImage(
        DrawingRenderer(None),
        DrawnImageStore(database, root),
        lambda: datetime(2026, 12, 14, tzinfo=UTC),
    )


def test_a_drawn_png_is_attached_to_the_runs_reply(tmp_path: Path) -> None:
    database, run = _chat(tmp_path)
    root = tmp_path / "attachments"
    tool = _tool(database, root)
    result = _draw(tool, run, {"kind": "svg", "code": _RED_SVG, "width": 200, "height": 100})
    assert not result.is_error, result.text
    assert [image.mime_type for image in result.images] == ["image/jpeg"]
    store = AttachmentStore(database, root)
    assert store.by_message(run.require_conversation_id()) == {}
    with connect(database) as db:
        key = cast(str, db.execute("SELECT id FROM attachments").fetchone()[0])
        # A device can never claim a picture a run drew.
        with pytest.raises(AttachmentUnavailable):
            unclaimed_rows(db, run.require_conversation_id(), [key])
    assert finish_chat_message(database, run, Done(), "Here is your drawing.")
    claimed = store.by_message(run.require_conversation_id())
    (message_id, records), *_ = claimed.items()
    reply = ConversationStore(database).list_messages(run.require_conversation_id())[-1]
    assert reply.id == message_id and reply.role == "assistant"
    assert [(r.kind, r.name, r.media_type, r.width, r.height) for r in records] == [
        ("image", DRAWN_NAME, "image/png", 200, 100)
    ]
    assert _size(store.path(records[0].id).read_bytes()) == (200, 100)
    assert image_size(result.images[0].data) == (200, 100)


def test_the_model_sees_a_copy_at_most_1568_px_and_the_reply_keeps_the_full_png(
    tmp_path: Path,
) -> None:
    """Found in review-526-r1: the full PNG (up to 2048 px and 5 MiB) went back to the
    model as its image, past what a provider may take as one image."""
    database, run = _chat(tmp_path)
    root = tmp_path / "attachments"
    result = _draw(
        _tool(database, root), run, {"kind": "svg", "code": _RED_SVG, "width": 2048, "height": 1024}
    )
    assert not result.is_error, result.text
    (image,) = result.images
    assert image.mime_type == "image/jpeg"
    assert image_size(image.data) == (PREVIEW_EDGE, PREVIEW_EDGE // 2)
    assert finish_chat_message(database, run, Done(), "Wide.")
    (records,) = AttachmentStore(database, root).by_message(run.require_conversation_id()).values()
    assert _size(AttachmentStore(database, root).path(records[0].id).read_bytes()) == (2048, 1024)


def test_a_run_draws_at_most_one_messages_worth_of_pictures(tmp_path: Path) -> None:
    database, run = _chat(tmp_path)
    tool = _tool(database, tmp_path / "attachments")
    arguments: JsonObject = {"kind": "svg", "code": _RED_SVG, "width": 16, "height": 16}
    results = [_draw(tool, run, arguments) for _ in range(MAX_PER_MESSAGE + 1)]
    assert [result.is_error for result in results] == [False] * MAX_PER_MESSAGE + [True]


def test_bad_arguments_are_refused_before_any_render(tmp_path: Path) -> None:
    database, run = _chat(tmp_path)
    tool = _tool(database, tmp_path / "attachments")
    assert _draw(tool, run, {"kind": "png", "code": _RED_SVG}).is_error
    assert _draw(tool, run, {"kind": "svg", "code": _RED_SVG, "width": 4096}).is_error
    assert not (tmp_path / "attachments").exists()
