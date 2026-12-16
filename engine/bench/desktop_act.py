"""Measure Mac desktop look and per-path action latency (task 609).

Runs against a disposable TextEdit document on a Mac. Each input path
the budget covers gets its own samples, with the path the step actually
took printed: cua click, cua key, the owner's real pointer/keyboard
(owner away), and pid-targeted events (owner present). One warm-up step
per path is unmeasured, so a first-step driver signature check does not
land in the samples. A path that cannot be taken (no cua-driver, an AX
click) is reported as skipped with the note it produced, never faked.
"""

import asyncio
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory, gettempdir
from time import monotonic, perf_counter

from maxd.desktop.escape_stop import EscapeStop, bind_input
from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, DesktopService

_MARKER = "max-desktop-benchmark"
_APP = "com.apple.TextEdit"
_SAMPLES = 10
_BUDGET_MS = 150


class _Presence:
    """A fixed owner presence, so real and pid paths can both be timed."""

    def __init__(self, away: bool) -> None:
        self._away = away

    def away(self) -> bool:
        return self._away

    def note_own_input(self, began: float, ended: float) -> None:
        pass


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


async def _act(service: DesktopService, step: Step) -> tuple[float, str | None]:
    """One timed step on a fresh look; its milliseconds and path note."""
    await service.look(None, None, str)
    target = service.resolve(step, None)
    if target.app != _APP:
        raise DesktopError("TextEdit is no longer frontmost.")
    started = perf_counter()
    outcome = await service.apply(target, step)
    return (perf_counter() - started) * 1000, outcome.path_note


async def _measure_path(
    service: DesktopService, label: str, step: Step, expected: str
) -> float | None:
    """Warm up, then sample ``step``; print the path taken and its p50.

    Returns the p50, or ``None`` when the step did not take the
    expected path (the note says what it took instead).
    """
    _, note = await _act(service, step)
    if note is None or not note.startswith(f"Path: {expected}"):
        print(f"{label}: skipped, step took {note!r}")
        return None
    samples: list[float] = []
    for _ in range(_SAMPLES):
        elapsed, note = await _act(service, step)
        if note is None or not note.startswith(f"Path: {expected}"):
            print(f"{label}: skipped mid-run, step took {note!r}")
            return None
        samples.append(elapsed)
    p50 = median(samples)
    print(f"{label}: path={expected} samples={_SAMPLES} p50={p50:.1f} ms ({note})")
    return p50


async def measure() -> int:
    driver = MacDriver(Path(gettempdir()) / "max-bench-data")
    service = DesktopService(driver, monotonic)
    looks: list[float] = []
    results: dict[str, float | None] = {}
    try:
        async with service.actions:
            ref = await wait_for_editor(service)
            for _ in range(_SAMPLES):
                started = perf_counter()
                await service.look(None, None, str)
                looks.append((perf_counter() - started) * 1000)
            click = Step(action="click", ref=ref)
            key = Step(action="press", ref=ref, key="right")
            paths = driver.paths
            auto = paths.config
            # cua paths: driver auto, owner present (cua ignores presence).
            paths.config = replace(auto, mode="auto")
            paths.presence = _Presence(away=False)
            results["cua click"] = await _measure_path(service, "cua click", click, "cua")
            results["cua key"] = await _measure_path(service, "cua key", key, "cua")
            # Real pointer/keyboard: no cua-driver, owner away.
            paths.config = replace(auto, mode="off")
            paths.presence = _Presence(away=True)
            results["real"] = await _measure_path(service, "real", key, "real")
            # Pid-targeted events: no cua-driver, owner present.
            paths.presence = _Presence(away=False)
            results["pid"] = await _measure_path(service, "pid", key, "pid")
            paths.config = auto
    finally:
        await service.close()
    print(f"look: samples={_SAMPLES} p50={median(looks):.1f} ms")
    measured = [p50 for p50 in results.values() if p50 is not None]
    if not measured:
        print("no path could be measured")
        return 1
    return int(any(p50 > _BUDGET_MS for p50 in measured))


async def measure_armed() -> int:
    stop = EscapeStop(monotonic)
    owner = asyncio.current_task()

    async def abort(_run: str) -> None:
        if owner is not None:
            owner.cancel()

    async with stop.running(abort):
        try:
            async with asyncio.timeout(5):
                while stop.readiness() != "ready":
                    if stop.readiness() == "needs_input_monitoring":
                        print("escape scope: needs Input Monitoring in the isolated benchmark")
                        return 2
                    await asyncio.sleep(0.01)
        except TimeoutError:
            print("escape scope: unavailable")
            return 2
        with bind_input(stop, "desktop-benchmark"):
            result = await measure()
        return result if stop.readiness() == "ready" else 2


def main() -> int:
    with TemporaryDirectory(prefix="max-desktop-bench-") as directory:
        document = Path(directory) / "max-desktop-bench.txt"
        document.write_text(_MARKER, encoding="utf-8")
        subprocess.run(["open", "-b", _APP, str(document)], check=True, timeout=5)
        return asyncio.run(measure_armed() if "--esc-scope" in sys.argv else measure())


if __name__ == "__main__":
    raise SystemExit(main())
