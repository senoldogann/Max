"""Screenshots after a fill (tasks 310, 359).

On the host a fill landed on, a screenshot is refused for the rest of
the run: the page may show the filled value where no mask covers it.
On another host, a screenshot on a run with a registered secret still
masks the locators of every password and filled secret field; when
the mask cannot be built, it is refused instead of showing the secret.
"""

import asyncio
import struct
import zlib
from pathlib import Path

from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.upload_read import UploadFiles
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.snapshot import parse_snapshot
from support.gates import FullAutoGate
from support.vault_fill_fixture import (
    SECRET,
    FillUrls,
    field_length,
    ref_for,
    serve_https_pages,
    setup_vault_tools,
)


def _decode_png(png: bytes) -> tuple[int, int, int, bytes]:
    """(width, height, channels, raw RGB pixels) from a PNG, stdlib only."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    width = height = channels = 0
    data = b""
    while pos < len(png):
        length, kind = struct.unpack(">I4s", png[pos : pos + 8])
        chunk = png[pos + 8 : pos + 8 + length]
        if kind == b"IHDR":
            width, height, _, color_type, _, _, _ = struct.unpack(">IIBBBBB", chunk)
            channels = {0: 1, 2: 3, 6: 4}[color_type]
        elif kind == b"IDAT":
            data += chunk
        elif kind == b"IEND":
            break
        pos += 12 + length
    raw = zlib.decompress(data)
    stride = width * channels
    pixels = bytearray(width * height * channels)
    previous = bytearray(stride)
    cursor = 0
    for y in range(height):
        filter_type = raw[cursor]
        cursor += 1
        line = bytearray(raw[cursor : cursor + stride])
        cursor += stride
        for x in range(stride):
            left = line[x - channels] if x >= channels else 0
            up = previous[x]
            upper_left = previous[x - channels] if x >= channels else 0
            if filter_type == 1:
                line[x] = (line[x] + left) & 0xFF
            elif filter_type == 2:
                line[x] = (line[x] + up) & 0xFF
            elif filter_type == 3:
                line[x] = (line[x] + (left + up) // 2) & 0xFF
            elif filter_type == 4:
                pa = abs(up - upper_left)
                pb = abs(left - upper_left)
                pc = abs(left + up - 2 * upper_left)
                predictor = left if (pa <= pb and pa <= pc) else (up if pb <= pc else upper_left)
                line[x] = (line[x] + predictor) & 0xFF
        pixels[y * stride : (y + 1) * stride] = line
        previous = line
    return width, height, channels, bytes(pixels)


def _colors_in(png: bytes, box: tuple[float, float, float, float]) -> set[tuple[int, int, int]]:
    """The distinct RGB colors in a screenshot region, away from its edges."""
    width, _, channels, pixels = _decode_png(png)
    x0, y0 = int(box[0]) + 10, int(box[1]) + 5
    x1, y1 = int(box[0] + box[2]) - 10, int(box[1] + box[3]) - 5
    colors: set[tuple[int, int, int]] = set()
    for y in range(y0, y1):
        for x in range(x0, x1):
            index = (y * width + x) * channels
            colors.add((pixels[index], pixels[index + 1], pixels[index + 2]))
    return colors


def test_a_screenshot_after_a_fill_is_refused_on_that_host_only(tmp_path: Path) -> None:
    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        files = BrowserFileTools(
            browser, FullAutoGate(), UploadFiles.on_this_mac(tmp_path, tmp_path / "data")
        )
        view = browser.view(run_context.run_id, str)
        try:
            first = await view.navigate(urls[0])
            ref = ref_for(first, "textbox", "Password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert not result.is_error, result.text
            assert await field_length(
                browser,
                run_context.run_id,
                "() => document.getElementById('password').value.length",
            ) == len(SECRET)
            session = await browser.session()
            snapshot = await session.snapshot(run_context.run_id)
            boxes = [
                line.box
                for line in parse_snapshot(snapshot.text)
                if line.ref == ref and line.box is not None
            ]
            assert len(boxes) == 1
            box = boxes[0]
            region = (box.x, box.y, box.width, box.height)
            plain = await view.screenshot(None, ApprovedRead(await view.current_url(), True))
            assert len(_colors_in(plain.png, region)) > 1
            # Task 359: no screenshot on the filled host this run, even
            # though the mask would cover this field.
            refused = await files.screenshot(run_context, {})
            assert refused.is_error
            assert "may show the filled value" in refused.text
            assert refused.images == ()
            # Another host is unaffected: its screenshot still masks
            # the secret fields (task 310).
            other = await view.navigate(urls.xframe)
            other_ref = ref_for(other, "textbox", "Frame password")
            session = await browser.session()
            other_snapshot = await session.snapshot(run_context.run_id)
            other_boxes = [
                line.box
                for line in parse_snapshot(other_snapshot.text)
                if line.ref == other_ref and line.box is not None
            ]
            assert len(other_boxes) == 1
            other_box = other_boxes[0]
            other_region = (other_box.x, other_box.y, other_box.width, other_box.height)
            shot = await files.screenshot(run_context, {})
            assert not shot.is_error, shot.text
            assert len(shot.images) == 1
            assert len(_colors_in(shot.images[0].data, other_region)) == 1
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))
