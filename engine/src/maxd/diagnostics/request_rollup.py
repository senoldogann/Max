"""Per-minute rollup of ``request_answered`` lines with 30-day retention (task 837).

The sink keeps every request line in its rotated file. This rollup keeps one
small bucket per minute, method, route, status and code, so request counts and
latency stay available for 30 days without keeping every request line. Daily
rows keep exactly 30 UTC days, today included, with separate failure state.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from math import isfinite
from pathlib import Path
from stat import S_ISREG
from tempfile import NamedTemporaryFile
from threading import Condition, Lock, Thread
from typing import get_args

from maxd.diagnostics.lines import RequestAnswered, RequestMethod
from maxd.providers.base import ErrorCode

REQUEST_ROLLUP_FILE_NAME = "request-rollup.jsonl"
DAILY_ROLLUP_FILE_NAME = "daily-rollup.jsonl"
RETENTION_DAYS = 30  # daily: exactly 30 UTC days, today included (task 957)
FILE_MODE = 0o600
_MAX_FILE = 64 * 1024 * 1024
_MAX_ROW = 1024
_MAX_DAILY_FILE = 1024 * 1024
_MAX_DAILY_ROW = 256
_MAX_BUCKETS = 130_000
_MAX_PENDING = 1024
_METHODS = frozenset(get_args(RequestMethod.__value__))
_CODES = frozenset(get_args(ErrorCode))
_ROUTE = re.compile(r"<other>|/[A-Za-z0-9_{}./:-]{1,127}")
_LOG = logging.getLogger(__name__)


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


@dataclass(frozen=True, slots=True)
class DailyCount:
    """One UTC day's 5xx response and engine restart counts; no request content."""

    day: str
    responses_5xx: int
    restarts: int


def _minute_of(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M")


def _day_of(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%d")


def _daily_row(raw: bytes) -> DailyCount:
    if len(raw) > _MAX_DAILY_ROW:
        raise ValueError
    row = DailyCount(**json.loads(raw))
    if (
        date.fromisoformat(row.day).isoformat() != row.day
        or type(row.responses_5xx) is not int
        or type(row.restarts) is not int
        or any(not (0 <= value < 2**63) for value in (row.responses_5xx, row.restarts))
    ):
        raise ValueError
    return row


def _merged_daily(
    day: str, disk: DailyCount | None, base: DailyCount | None, current: DailyCount
) -> DailyCount:
    """On-disk count plus this writer's delta since its last snapshot."""
    return DailyCount(
        day,
        max(
            0,
            (disk.responses_5xx if disk else 0)
            + current.responses_5xx
            - (base.responses_5xx if base else 0),
        ),
        max(0, (disk.restarts if disk else 0) + current.restarts - (base.restarts if base else 0)),
    )


def _daily_encode(row: DailyCount) -> bytes:
    return (json.dumps(asdict(row), separators=(",", ":"), allow_nan=False) + "\n").encode()


def _row(raw: bytes) -> RequestMinute:
    if len(raw) > _MAX_ROW:
        raise ValueError
    bucket = RequestMinute(**json.loads(raw))
    when = datetime.fromisoformat(bucket.minute)
    if (
        _minute_of(when.replace(tzinfo=UTC)) != bucket.minute
        or bucket.method not in _METHODS
        or _ROUTE.fullmatch(bucket.route) is None
        or (bucket.code is not None and bucket.code not in _CODES)
        or not (type(bucket.status) is int and 100 <= bucket.status <= 599)
        or not (type(bucket.count) is int and 0 < bucket.count < 2**63)
        or any(
            type(value) not in (int, float) or not isfinite(value) or value < 0
            for value in (bucket.duration_ms_sum, bucket.duration_ms_max)
        )
        or bucket.duration_ms_max > bucket.duration_ms_sum
    ):
        raise ValueError
    return bucket


def _encode(bucket: RequestMinute) -> bytes:
    return (json.dumps(asdict(bucket), separators=(",", ":"), allow_nan=False) + "\n").encode()


class RequestRollup:
    """The HTTP path queues counters; one writer compacts at most hourly unless needed."""

    def __init__(self, directory: Path, clock: Callable[[], datetime] | None = None) -> None:
        self._directory = directory
        self._path = directory / REQUEST_ROLLUP_FILE_NAME
        self._daily_path = directory / DAILY_ROLLUP_FILE_NAME
        self._clock = clock or (lambda: datetime.now(UTC))
        self._buckets: dict[tuple[str, str, str, int, str | None], RequestMinute] = {}
        self._daily: dict[str, DailyCount] = {}
        self._daily_written: dict[str, DailyCount] = {}
        self._daily_dirty = False
        self._loaded = False
        self._daily_loaded = False
        self._bytes = 0
        self._hour: str | None = None
        self._compact = False
        self._daily_compact = False
        self._data_lock, self._queue_lock, self._errors_lock = Lock(), Condition(), Lock()
        self._errors: Counter[str] = Counter()
        self._pending: deque[tuple[RequestAnswered | None, datetime]] = deque()
        self._worker: Thread | None = None
        self._closed = False

    @property
    def failures(self) -> int:
        with self._errors_lock:
            return self._errors.total()

    def _failed(self, reason: str, count: int = 1) -> None:
        with self._errors_lock:
            first = not self._errors[reason]
            self._errors[reason] += count
        if first:
            _LOG.warning("diagnostics_request_rollup_failed", extra={"reason": reason})

    def offer(self, line: RequestAnswered, at: datetime) -> None:
        self._offer(line, at)

    def record_restart(self, at: datetime) -> None:
        """Queue one engine start for the day's restart count; never raises."""
        self._offer(None, at)

    def _offer(self, line: RequestAnswered | None, at: datetime) -> None:
        with self._queue_lock:
            if self._closed or len(self._pending) >= _MAX_PENDING:
                dropped = "closed" if self._closed else "queue_full"
            else:
                self._pending.append((line, at))
                if self._worker is not None:
                    self._queue_lock.notify()
                    return
                worker = Thread(target=self._drain, daemon=True, name="max-request-rollup")
                try:
                    worker.start()
                except RuntimeError:
                    self._pending.pop()
                    dropped = "worker_start"
                else:
                    self._worker = worker
                    return
        self._failed(dropped)

    def _drain(self) -> None:
        with self._queue_lock:
            try:
                while self._queue_lock.wait_for(lambda: self._pending or self._closed, 1.0):
                    if not self._pending:
                        return
                    line, at = self._pending.popleft()
                    self._queue_lock.release()
                    try:
                        with self._data_lock:
                            if line is None:
                                self._count_daily_safely(at, restart=True)
                            else:
                                self._record(line, at)
                            with self._queue_lock:
                                drained = not self._pending
                            if drained:
                                self._flush_daily()
                    finally:
                        self._queue_lock.acquire()
            finally:
                self._worker = None

    def close(self) -> None:
        with self._queue_lock:
            self._closed = True
            self._queue_lock.notify()
            worker = self._worker
        if worker is not None:
            worker.join(3.0)
            if worker.is_alive():
                with self._queue_lock:
                    self._failed("drain_timeout", max(1, len(self._pending)))
                    self._pending.clear()

    def _record(self, line: RequestAnswered, at: datetime) -> None:
        try:
            self._record_minute(line, at)
        except Exception:
            self._compact = True
            self._failed("write")
        if 500 <= line.status < 600:
            self._count_daily_safely(at, restart=False)

    def _record_minute(self, line: RequestAnswered, at: datetime) -> None:
        self._load_once(at)
        minute = _minute_of(at)
        hour = minute[:13]
        if self._hour != hour:
            self._compact = self._prune(at) or self._compact or self._hour is not None
        key = (minute, line.method, line.route, line.status, line.code)
        previous = self._buckets.get(key)
        if previous is None and len(self._buckets) >= _MAX_BUCKETS:
            self._failed("bucket_limit")
            return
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
        if self._compact or self._bytes + _MAX_ROW > _MAX_FILE:
            self._rewrite()
        else:
            self._append(bucket)
        self._hour = hour

    def buckets(self) -> tuple[RequestMinute, ...]:
        with self._data_lock:
            try:
                now = self._clock()
                self._load_once(now)
                self._compact = self._prune(now) or self._compact
                if self._compact:
                    self._rewrite()
            except (OSError, ValueError):
                self._failed("read")
            return self._snapshot()

    def _snapshot(self) -> tuple[RequestMinute, ...]:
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

    def daily_buckets(self) -> tuple[DailyCount, ...]:
        """Every retained daily count, oldest first; counts only, no request content."""
        with self._data_lock:
            try:
                now = self._clock()
                self._load_daily(now)
                self._daily_dirty = self._prune_daily(now) or self._daily_dirty
                self._flush_daily()
            except (OSError, ValueError):
                self._failed("daily_read")
            return tuple(sorted(self._daily.values(), key=lambda row: row.day))

    def _count_daily_safely(self, at: datetime, *, restart: bool) -> None:
        try:
            self._count_daily(at, restart=restart)
        except Exception:
            self._daily_compact = True
            self._failed("daily_write")

    def _count_daily(self, at: datetime, *, restart: bool) -> None:
        self._load_daily(at)
        self._daily_dirty = self._prune_daily(at) or self._daily_dirty
        day = _day_of(at)
        previous = self._daily.get(day)
        responses_5xx = 0 if previous is None else previous.responses_5xx
        restarts = 0 if previous is None else previous.restarts
        if restart:
            restarts += 1
        else:
            responses_5xx += 1
        self._daily[day] = DailyCount(day, responses_5xx, restarts)
        self._daily_dirty = True

    def _flush_daily(self) -> None:
        if not (self._daily_dirty or self._daily_compact):
            return
        try:
            self._rewrite_daily()
        except Exception:
            self._failed("daily_write")

    def _read_daily_rows(self, *, report: bool = False) -> dict[str, DailyCount]:
        descriptor = os.open(self._daily_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _MAX_DAILY_FILE:
                raise OSError("daily rollup is not a bounded single-link regular file")
            data = stream.read(_MAX_DAILY_FILE + 1)
        if len(data) > _MAX_DAILY_FILE:
            raise OSError("daily rollup file exceeds its size limit")
        rows: dict[str, DailyCount] = {}
        for raw in data.splitlines():
            try:
                row = _daily_row(raw)
            except (TypeError, ValueError, OverflowError, RecursionError):
                if report:
                    self._daily_compact = True
                    self._failed("daily_row")
                continue
            if report and row.day in rows:
                self._daily_compact = True
            rows[row.day] = row
        return rows

    def _load_daily(self, at: datetime) -> None:
        if self._daily_loaded:
            return
        try:
            rows = self._read_daily_rows(report=True)
        except FileNotFoundError:
            self._daily_loaded = True
            return
        cutoff = _day_of(at - timedelta(days=RETENTION_DAYS - 1))
        for day, row in rows.items():
            if day < cutoff:
                self._daily_compact = True
            else:
                self._daily[day] = row
        self._daily_written = dict(self._daily)
        self._daily_loaded = True

    def _prune_daily(self, at: datetime) -> bool:
        cutoff = _day_of(at - timedelta(days=RETENTION_DAYS - 1))
        expired = [day for day in self._daily if day < cutoff]
        for day in expired:
            del self._daily[day]
        return bool(expired)

    def _rewrite_daily(self) -> None:
        """Re-read under a sidecar flock and merge deltas (task 957)."""
        self._directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock_path = self._directory / (DAILY_ROLLUP_FILE_NAME + ".lock")
        descriptor = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, FILE_MODE)
        with os.fdopen(descriptor, "wb") as lock:
            os.fchmod(lock.fileno(), FILE_MODE)
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                try:
                    on_disk = self._read_daily_rows()
                except FileNotFoundError:
                    on_disk = {}
                cutoff = _day_of(self._clock() - timedelta(days=RETENTION_DAYS - 1))
                merged: dict[str, DailyCount] = {}
                for day in sorted(set(on_disk) | set(self._daily)):
                    if day < cutoff:
                        continue
                    current = self._daily.get(day)
                    if current is None:
                        merged[day] = on_disk[day]
                        continue
                    merged[day] = _merged_daily(
                        day, on_disk.get(day), self._daily_written.get(day), current
                    )
                with NamedTemporaryFile(
                    dir=self._directory, prefix=".daily-rollup-", delete=False
                ) as stream:
                    temporary = Path(stream.name)
                    try:
                        stream.writelines(_daily_encode(merged[day]) for day in sorted(merged))
                        os.fchmod(stream.fileno(), FILE_MODE)
                        stream.close()
                        os.replace(temporary, self._daily_path)
                    finally:
                        temporary.unlink(missing_ok=True)
                self._daily = merged
                self._daily_written = dict(merged)
                self._daily_dirty = False
                self._daily_compact = False
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _load_once(self, at: datetime) -> None:
        if self._loaded:
            return
        try:
            descriptor = os.open(self._path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            self._loaded = True
            return
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise OSError("rollup source is not a single-link regular file")
            self._bytes = info.st_size
            tail = max(0, self._bytes - _MAX_FILE)
            stream.seek(max(0, tail - 1))
            aligned = not tail or stream.read(1) == b"\n"
            data = BytesIO(stream.read(_MAX_FILE))
        if tail:
            self._compact = True
            self._failed("file_limit")
        if not aligned:
            data.readline()
        cutoff = _minute_of(at - timedelta(days=RETENTION_DAYS))
        for raw in data:
            try:
                bucket = _row(raw)
            except (TypeError, ValueError, OverflowError, RecursionError):
                self._compact = True
                self._failed("row")
                continue
            key = (bucket.minute, bucket.method, bucket.route, bucket.status, bucket.code)
            if bucket.minute < cutoff:
                self._compact = True
            elif len(self._buckets) < _MAX_BUCKETS or key in self._buckets:
                self._buckets[key] = bucket
            else:
                self._compact = True
                self._failed("bucket_limit")
        self._loaded = True

    def _prune(self, at: datetime) -> bool:
        cutoff = _minute_of(at - timedelta(days=RETENTION_DAYS))
        expired = [key for key in self._buckets if key[0] < cutoff]
        for key in expired:
            del self._buckets[key]
        return bool(expired)

    def _append(self, bucket: RequestMinute) -> None:
        self._directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        data = _encode(bucket)
        descriptor = os.open(
            self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, FILE_MODE
        )
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), FILE_MODE)
            stream.write(data)
        self._bytes += len(data)

    def _rewrite(self) -> None:
        self._directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        with NamedTemporaryFile(
            dir=self._directory, prefix=".request-rollup-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            try:
                stream.writelines(map(_encode, self._buckets.values()))
                size = stream.tell()
                stream.close()
                os.replace(temporary, self._path)
            finally:
                temporary.unlink(missing_ok=True)
        self._bytes = size
        self._compact = False
