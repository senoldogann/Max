"""Benchmark: p50/p95 click-to-settle over 50 clicks on a fixture page.

Run from engine/: ``uv run python bench/browser_act.py --headless``
Without --headless it opens the bundled Chromium headed; --channel chrome
uses branded Chrome.
"""

import argparse
import asyncio
import tempfile
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from maxd.browser.driver import BrowserConfig, ChromeSession, Step, parse_snapshot_refs

CLICKS = 50

PAGE = """<!doctype html>
<html><head><title>Bench</title></head><body>
<button id="count" onclick="const out = document.getElementById('out');
  out.textContent = String(Number(out.textContent) + 1)">Count</button>
<div id="out">0</div>
</body></html>
"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def serve_page() -> Generator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def percentile(values: list[int], fraction: float) -> int:
    ordered = sorted(values)
    index = min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))
    return ordered[index]


async def bench(url: str, channel: str | None, headless: bool) -> list[int]:
    with tempfile.TemporaryDirectory() as profile:
        config = BrowserConfig(profile_dir=Path(profile), channel=channel, headless=headless)
        async with ChromeSession(config) as session:
            await session.navigate(url)
            snapshot = await session.snapshot()
            button_ref = next(
                ref
                for ref, element in parse_snapshot_refs(snapshot.text).items()
                if element.role == "button" and element.name == "Count"
            )
            elapsed: list[int] = []
            for _ in range(CLICKS):
                result = await session.act([Step(action="click", ref=button_ref)])
                step = result.results[0]
                if not step.ok:
                    raise RuntimeError(f"click failed: {step.error}")
                elapsed.append(step.elapsed_ms)
            return elapsed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", default=None, help="browser channel, e.g. chrome")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    with serve_page() as url:
        elapsed = asyncio.run(bench(url, args.channel, args.headless))
    print(
        f"click-to-settle over {CLICKS} clicks: "
        f"p50={percentile(elapsed, 0.50)} ms p95={percentile(elapsed, 0.95)} ms"
    )


if __name__ == "__main__":
    main()
