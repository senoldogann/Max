"""Benchmark: p50/p95 click-to-settle and click-to-settled-diff-text over 50 clicks.

The second number is the real budget (p50 at most 200 ms): one gated browser
tool call until settled diff text is ready, including re-validation and rendering.

Run from engine/: ``uv run python bench/browser_act.py --headless``
Without --headless it opens the bundled Chromium headed; --channel chrome
uses branded Chrome. Add ``--live`` to keep a real WebSocket watcher active during
the gated tool measurements. Add ``--motion`` to test continuous visual changes.
"""

import argparse
import asyncio
import contextlib
import json
import re
import tempfile
import threading
import time
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from live_browser import live_server
from websockets.asyncio.client import connect

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.browser.driver import BrowserConfig, ChromeSession, Step, parse_snapshot_refs
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService

CLICKS = 50
RUN = "bench-act"
_CONTEXT = RunContext(RUN, "full_auto", None, "fixture-chat", ConversationTaint(False))


class _AllowEveryAction:
    """Allows every action: the benchmark times the tool path, not the approval policy."""

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(True)


PAGE = """<!doctype html>
<html><head><title>Bench</title></head><body>
<button id="count" onclick="const out = document.getElementById('out');
  out.textContent = String(Number(out.textContent) + 1)">Count</button>
<div id="out">0</div>
</body></html>
"""


MOTION = """<style>
@keyframes slide { from { transform: translateX(0); } to { transform: translateX(650px); } }
#motion { position: fixed; bottom: 20px; left: 20px; width: 260px; height: 60px;
          background: linear-gradient(90deg, navy, teal); color: white;
          animation: slide 1s linear infinite alternate; }
</style><div id="motion">A changing page with navigation and plain text</div>"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        page = (
            PAGE.replace("</body>", f"{MOTION}</body>") if self.path.endswith("?motion=1") else PAGE
        )
        body = page.encode()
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
        config = BrowserConfig(
            profile_dir=Path(profile),
            runs_dir=Path(profile).parent / "runs",
            channel=channel,
            headless=headless,
        )
        async with ChromeSession(config) as session:
            await session.navigate(RUN, url)
            snapshot = await session.snapshot(RUN)
            button_ref = next(
                ref
                for ref, element in parse_snapshot_refs(snapshot.text).items()
                if element.role == "button" and element.name == "Count"
            )
            elapsed: list[int] = []
            for _ in range(CLICKS):
                result = await session.act(RUN, [Step(action="click", ref=button_ref)])
                step = result.results[0]
                if not step.ok:
                    raise RuntimeError(f"click failed: {step.error}")
                elapsed.append(step.elapsed_ms)
            return elapsed


@asynccontextmanager
async def watching(browser: BrowserService, data_dir: Path, live: bool) -> AsyncIterator[None]:
    if not live:
        yield
        return
    async with (
        live_server(browser, data_dir) as (port, token),
        connect(
            f"ws://127.0.0.1:{port}/v1/live", additional_headers={"X-Max-API": "3"}
        ) as websocket,
    ):
        await websocket.send(json.dumps({"token": token}))
        await websocket.send(json.dumps({"watch": "browser"}))
        if not isinstance(await asyncio.wait_for(websocket.recv(), timeout=5), bytes):
            raise RuntimeError("the live view did not send a frame")
        frames = 0
        received_bytes = 0

        async def receive_frames() -> None:
            nonlocal frames, received_bytes
            async for frame in websocket:
                if isinstance(frame, bytes):
                    frames += 1
                    received_bytes += len(frame)

        started = time.monotonic()
        task = asyncio.create_task(receive_frames())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if frames == 0:
            raise RuntimeError("the live view sent no frames during the measured clicks")
        elapsed = time.monotonic() - started
        rate = received_bytes * 8 / elapsed / 1_000_000
        print(
            f"live view during clicks: {frames} frames, "
            f"{frames / elapsed:.1f} fps, {rate:.2f} Mbit/s"
        )


async def bench_view(url: str, channel: str | None, headless: bool, live: bool) -> list[int]:
    with tempfile.TemporaryDirectory() as profile:
        config = BrowserConfig(
            profile_dir=Path(profile),
            runs_dir=Path(profile).parent / "runs",
            channel=channel,
            headless=headless,
        )
        service = BrowserService(config, None, HANDOFF_KEEP_SECONDS)
        tools = BrowserTools(service, _AllowEveryAction())
        try:
            full = await tools.navigate(_CONTEXT, {"url": url})
            match = re.search(r'- button "Count" \[ref=((?:f\d+)?e\d+)\]', full.text)
            if full.is_error or match is None:
                raise RuntimeError(f"no Count button in view:\n{full.text}")
            button_ref = match.group(1)
            elapsed: list[int] = []
            async with watching(service, Path(profile), live):
                for _ in range(CLICKS):
                    started = time.monotonic()
                    acted = await tools.act(
                        _CONTEXT, {"steps": [{"action": "click", "ref": button_ref}]}
                    )
                    elapsed.append(round((time.monotonic() - started) * 1000))
                    if acted.is_error or "step 1 click: ok" not in acted.text:
                        raise RuntimeError(f"click failed:\n{acted.text}")
            return elapsed
        finally:
            await service.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", default=None, help="browser channel, e.g. chrome")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--live", action="store_true", help="watch during the gated clicks")
    parser.add_argument("--motion", action="store_true", help="use continuous compositor motion")
    args = parser.parse_args()
    with serve_page() as url:
        if args.motion:
            url += "?motion=1"
        elapsed = asyncio.run(bench(url, args.channel, args.headless))
        view_elapsed = asyncio.run(bench_view(url, args.channel, args.headless, args.live))
    print(
        f"click-to-settle over {CLICKS} clicks: "
        f"p50={percentile(elapsed, 0.50)} ms p95={percentile(elapsed, 0.95)} ms"
    )
    print(
        f"click-to-settled-diff-text over {CLICKS} clicks: "
        f"p50={percentile(view_elapsed, 0.50)} ms p95={percentile(view_elapsed, 0.95)} ms"
    )


if __name__ == "__main__":
    main()
