"""Measure desktop live view fps, wire bitrate and encoder p50/p95 on a Mac.

Run from engine/ in an unlocked, non-sensitive Mac test session with
Screen Recording already granted: uv run python bench/live_desktop.py
"""

import argparse
import asyncio
import json
import socket
import statistics
import tempfile
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import uvicorn
from websockets.asyncio.client import connect

from maxd.api import create_app
from maxd.live.desktop import DesktopLiveHub
from maxd.live.desktop_frames import unpack_key_payload
from maxd.live.frames import FrameType, StreamKind, decode_frame
from maxd.settings import Settings
from maxd.store import DeviceTokenStore


@asynccontextmanager
async def desktop_server(data: Path) -> AsyncGenerator[tuple[str, str, DesktopLiveHub]]:
    settings = Settings(data_dir=data)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("desktop benchmark")
    hub = cast(DesktopLiveHub, app.state.desktop_live)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = cast(tuple[str, int], sock.getsockname())[1]
        server = uvicorn.Server(uvicorn.Config(app, interface="asgi3", log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        task.result()
                        raise RuntimeError("The benchmark server did not start.")
                    await asyncio.sleep(0.01)
            yield f"ws://127.0.0.1:{port}/v1/live", token, hub
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, 8)


async def measure(endpoint: str, token: str, seconds: float) -> tuple[int, int, float]:
    async with connect(endpoint, proxy=None) as websocket:
        await websocket.send(json.dumps({"token": token}))
        await websocket.send(json.dumps({"watch": "desktop"}))
        first = await asyncio.wait_for(websocket.recv(), 12)
        if not isinstance(first, bytes):
            raise RuntimeError(first)
        frame = decode_frame(first)
        if frame.stream is not StreamKind.DESKTOP or frame.frame_type is not FrameType.H264_KEY:
            raise RuntimeError("Desktop did not start with a key frame.")
        unpack_key_payload(frame.payload)
        start = time.monotonic()
        frames = total_bytes = 0
        while (remaining := start + seconds - time.monotonic()) > 0:
            try:
                wire = await asyncio.wait_for(websocket.recv(), remaining)
            except TimeoutError:
                break
            if not isinstance(wire, bytes):
                raise RuntimeError(wire)
            frames += 1
            total_bytes += len(wire)
        return frames, total_bytes, time.monotonic() - start


async def bench(seconds: float) -> None:
    with tempfile.TemporaryDirectory() as data:
        async with desktop_server(Path(data)) as (endpoint, token, hub):
            count, total_bytes, elapsed = await measure(endpoint, token, seconds)
            samples = list(hub.encode_samples_ms)
    if len(samples) < 2:
        raise RuntimeError("The desktop encoder did not produce enough frames.")
    fps = count / elapsed
    bitrate = total_bytes * 8 / elapsed / 1_000_000
    p50 = statistics.median(samples)
    p95 = statistics.quantiles(samples, n=20, method="inclusive")[18]
    print(f"desktop: {count} frames in {elapsed:.1f} s, {fps:.1f} fps, {bitrate:.2f} Mbit/s")
    print(f"submit-to-encoder-output: p50 {p50:.2f} ms, p95 {p95:.2f} ms")
    if fps < 30 or bitrate > 2 or p95 > 20:
        raise SystemExit("Desktop capture outside its budget.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", default=10, type=float)
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    asyncio.run(bench(args.seconds))


if __name__ == "__main__":
    main()
