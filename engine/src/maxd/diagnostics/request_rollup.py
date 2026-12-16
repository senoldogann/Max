"""Per-minute rollup of ``request_answered`` lines with 30-day retention (task 837).

The sink keeps every request line in its rotated file. This rollup keeps one
small bucket per minute, method, route, status and code, so request counts and
latency stay available for 30 days without keeping every request line.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.diagnostics.lines import RequestAnswered

REQUEST_ROLLUP_FILE_NAME = "request-rollup.jsonl"
RETENTION_DAYS = 30
FILE_MODE = 0o600


@dataclass(frozen=True, slots=True)
class RequestMinute:
    """One minute's requests for one method, route, status and code."""

    minute: str
    method: str
    route: str
    status: int
    code: str | None
    count: int
    duration_ms_sum: float
    duration_ms_max: float


def _minute_of(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M")


class RequestRollup:
    """Append-only minute buckets, compacted on minute change and pruned to 30 days."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._path = directory / REQUEST_ROLLUP_FILE_NAME
        self._buckets: dict[tuple[str, str, str, int, str | None], RequestMinute] = {}
        self._loaded = False
        self._minute: str | None = None

    def record(self, line: RequestAnswered, at: datetime) -> None:
        """Add one answered request to its minute bucket."""
        if not self._loaded:
            self._load()
            self._loaded = True
        minute = _minute_of(at)
        key = (minute, line.method, line.route, line.status, line.code)
        previous = self._buckets.get(key)
        bucket = RequestMinute(
            minute,
            line.method,
            line.route,
            line.status,
            line.code,
            1 if previous is None else previous.count + 1,
            line.duration_ms if previous is None else previous.duration_ms_sum + line.duration_ms,
            line.duration_ms
            if previous is None
            else max(previous.duration_ms_max, line.duration_ms),
        )
        self._buckets[key] = bucket
        if self._minute is not None and minute != self._minute:
            self._prune(at)
            self._rewrite()
        else:
            self._append(bucket)
        self._minute = minute

    def buckets(self) -> tuple[RequestMinute, ...]:
        """Every retained bucket, oldest first."""
        if not self._loaded:
            self._load()
            self._loaded = True
        return tuple(
            sorted(
                self._buckets.values(),
                key=lambda item: (
                    item.minute,
                    item.method,
                    item.route,
                    item.status,
                    item.code or "",
                ),
            )
        )

    def _load(self) -> None:
        try:
            text = self._path.read_text()
        except FileNotFoundError:
            return
        for raw in text.splitlines():
            try:
                data = json.loads(raw)
                bucket = RequestMinute(
                    str(data["minute"]),
                    str(data["method"]),
                    str(data["route"]),
                    int(data["status"]),
                    None if data["code"] is None else str(data["code"]),
                    int(data["count"]),
                    float(data["duration_ms_sum"]),
                    float(data["duration_ms_max"]),
                )
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                continue
            key = (
                bucket.minute,
                bucket.method,
                bucket.route,
                bucket.status,
                bucket.code,
            )
            self._buckets[key] = bucket

    def _prune(self, at: datetime) -> None:
        cutoff = _minute_of(at - timedelta(days=RETENTION_DAYS))
        self._buckets = {
            key: bucket for key, bucket in self._buckets.items() if bucket.minute >= cutoff
        }

    def _append(self, bucket: RequestMinute) -> None:
        self._directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        data = (json.dumps(asdict(bucket), separators=(",", ":")) + "\n").encode()
        descriptor = os.open(
            self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, FILE_MODE
        )
        try:
            os.fchmod(descriptor, FILE_MODE)
            os.write(descriptor, data)
        finally:
            os.close(descriptor)

    def _rewrite(self) -> None:
        self._directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self._path.with_name(f"{REQUEST_ROLLUP_FILE_NAME}.tmp")
        data = "".join(
            json.dumps(asdict(bucket), separators=(",", ":")) + "\n" for bucket in self.buckets()
        ).encode()
        descriptor = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, FILE_MODE
        )
        try:
            os.fchmod(descriptor, FILE_MODE)
            os.write(descriptor, data)
        finally:
            os.close(descriptor)
        os.replace(temporary, self._path)
