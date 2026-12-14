"""A device's status is decided in one module (task 520).

The expected column below is written by hand. The pure functions and the
SQL constant are each held to it, never to each other, so one shared wrong
edit in both still fails.
"""

import re
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.store import DeviceTokenStore, connect
from maxd.store.device_status import ACTIVE_SQL, DeviceStatus, device_status, is_active

_NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
_REVOKED_AT = "2026-12-13T11:00:00+00:00"

#: (pending_until relative to now in seconds, or None; revoked_at set) -> expected.
_TABLE: tuple[tuple[int | None, bool, DeviceStatus], ...] = (
    (None, False, "active"),
    (1, False, "waiting"),
    (0, False, "expired"),
    (-1, False, "expired"),
    (None, True, "revoked"),
    (1, True, "revoked"),
    (0, True, "revoked"),
    (-1, True, "revoked"),
)


def _pending(offset: int | None) -> float | None:
    return None if offset is None else (_NOW + timedelta(seconds=offset)).timestamp()


def _revoked(revoked: bool) -> str | None:
    return _REVOKED_AT if revoked else None


@pytest.mark.parametrize(("offset", "revoked", "expected"), _TABLE)
def test_status_follows_the_literal_table(
    offset: int | None, revoked: bool, expected: DeviceStatus
) -> None:
    """A deadline equal to now is expired; a revoked row is revoked whatever its deadline."""
    pending_until, revoked_at = _pending(offset), _revoked(revoked)
    assert device_status(pending_until, revoked_at, _NOW.timestamp()) == expected
    assert is_active(pending_until, revoked_at) is (expected == "active")


def _table_store(tmp_path: Path) -> tuple[DeviceTokenStore, dict[int, DeviceStatus]]:
    """A real migrated devices table with one row per combination of the literal table."""
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()
    expected: dict[int, DeviceStatus] = {}
    with closing(connect(store.database_path)) as db, db:
        for index, (offset, revoked, status) in enumerate(_TABLE):
            cursor = db.execute(
                "INSERT INTO devices (name, token_hash, created_at, kind, pending_until,"
                " revoked_at) VALUES (?, ?, ?, 'paired', ?, ?)",
                (
                    f"row {index}",
                    f"hash {index}",
                    _NOW.isoformat(),
                    _pending(offset),
                    _revoked(revoked),
                ),
            )
            assert cursor.lastrowid is not None
            expected[cursor.lastrowid] = status
    return store, expected


def _ids(expected: dict[int, DeviceStatus], status: DeviceStatus) -> set[int]:
    return {key for key, value in expected.items() if value == status}


def test_active_sql_selects_exactly_the_active_rows(tmp_path: Path) -> None:
    store, expected = _table_store(tmp_path)
    with closing(connect(store.database_path)) as db:
        rows = db.execute(f"SELECT id FROM devices WHERE {ACTIVE_SQL}").fetchall()
    assert {row[0] for row in rows} == _ids(expected, "active")


def test_store_transitions_agree_with_the_table_at_the_deadline(tmp_path: Path) -> None:
    """``pending`` and ``expire`` compare the deadline in SQL; at ``now`` equal to one row's
    deadline they split waiting from expired exactly as the literal table does."""
    store, expected = _table_store(tmp_path)
    assert {device.id for device in store.pending(_NOW)} == _ids(expected, "waiting")
    with closing(connect(store.database_path)) as db:
        before = {row[0] for row in db.execute("SELECT id FROM devices WHERE revoked_at IS NULL")}
    assert store.expire(_NOW)
    with closing(connect(store.database_path)) as db:
        after = {row[0] for row in db.execute("SELECT id FROM devices WHERE revoked_at IS NULL")}
    assert before - after == _ids(expected, "expired")


_SOURCE = Path(__file__).resolve().parents[2] / "src" / "maxd"
_HAND_WRITTEN = re.compile(r"pending_until\s+is\s+(not\s+)?(null|none)\b", re.IGNORECASE)
#: Files allowed to test the deadline column against NULL besides the status module.
_EXCEPTIONS: dict[str, str] = {
    "api/pairing.py": (
        "`_pending_out` raises when a row listed as pending has no deadline: a type guard"
        " on a row `pending()` already selected, not a classification"
    ),
}


def test_only_the_status_module_classifies_by_hand() -> None:
    """Every other reader goes through store/device_status.py (task 520, done when 1)."""
    found: dict[str, int] = {}
    for path in sorted(_SOURCE.rglob("*.py")):
        hits = len(_HAND_WRITTEN.findall(path.read_text(encoding="utf-8")))
        if hits:
            found[path.relative_to(_SOURCE).as_posix()] = hits
    assert found.pop("store/device_status.py") == 3
    assert found == {"api/pairing.py": 1}
    assert set(found) == set(_EXCEPTIONS)
