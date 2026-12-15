"""Measure Mac AX look and action latency on a disposable TextEdit document."""

import asyncio
import re
import subprocess
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory, gettempdir
from time import monotonic, perf_counter

from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, DesktopService

_MARKER = "max-desktop-benchmark"
_APP = "com.apple.TextEdit"
_SAMPLES = 30
_BUDGET_MS = 150


async def wait_for_editor(service: DesktopService) -> str:
    deadline = monotonic() + 8
    while monotonic() < deadline:
        try:
            view = await service.look(None, None, str)
        except DesktopError as error:
            if "Accessibility" in str(error):
                raise
        else:
            for line in view.splitlines():
                match = re.search(r"\[(a[0-9]+)\].*textarea", line)
                if match is not None and _MARKER in line and view.startswith(f"App: {_APP}\n"):
                    return match.group(1)
        await asyncio.sleep(0.06)
    raise DesktopError("The benchmark TextEdit document was not visible.")


async def measure() -> int:
    service = DesktopService(MacDriver(Path(gettempdir()) / "max-bench-data"), monotonic)
    looks: list[float] = []
    actions: list[float] = []
    try:
        async with service.actions:
            ref = await wait_for_editor(service)
            for _ in range(_SAMPLES):
                started = perf_counter()
                await service.look(None, None, str)
                looks.append((perf_counter() - started) * 1000)
                step = Step(action="press", ref=ref, key="right")
                target = service.resolve(step, None)
                if target.app != _APP:
                    raise DesktopError("TextEdit is no longer frontmost.")
                started = perf_counter()
                await service.apply(target, step)
                actions.append((perf_counter() - started) * 1000)
    finally:
        await service.close()
    print(f"{_SAMPLES} samples: look p50={median(looks):.1f} ms; act p50={median(actions):.1f} ms")
    return int(median(actions) > _BUDGET_MS)


def main() -> int:
    with TemporaryDirectory(prefix="max-desktop-bench-") as directory:
        document = Path(directory) / "max-desktop-bench.txt"
        document.write_text(_MARKER, encoding="utf-8")
        subprocess.run(["open", "-b", _APP, str(document)], check=True, timeout=5)
        return asyncio.run(measure())


if __name__ == "__main__":
    raise SystemExit(main())
