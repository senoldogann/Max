"""Chrome history import on a fake profile and a temp engine store (task 678)."""

import logging
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.browser.profile import (
    HISTORY_CONSENT_WARNING,
    ChromeRunningError,
    HistoryConsentError,
    HistoryNotFoundError,
    import_history,
)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
CANARY = "canary-title-678"
Row = tuple[str, str, int, datetime]


def chrome_time(visited: datetime) -> int:
    """Microseconds since 1601, as Chrome stores ``last_visit_time``."""
    return int((visited - datetime(1601, 1, 1, tzinfo=UTC)).total_seconds() * 1_000_000)


def make_source(tmp_path: Path, rows: list[Row]) -> Path:
    """A fake Chrome user data dir whose Default profile holds ``rows``."""
    source = tmp_path / "chrome"
    profile = source / "Default"
    profile.mkdir(parents=True, exist_ok=True)
    history = profile / "History"
    history.unlink(missing_ok=True)
    connection = sqlite3.connect(history)
    connection.execute(
        "create table urls (url text, title text, visit_count integer, last_visit_time integer)"
    )
    connection.executemany(
        "insert into urls values (?, ?, ?, ?)",
        [(url, title, visits, chrome_time(visited)) for url, title, visits, visited in rows],
    )
    connection.commit()
    connection.close()
    return source


def stored(database_path: Path) -> list[tuple[str, str, str, int]]:
    connection = sqlite3.connect(database_path)
    rows = connection.execute(
        "select url, title, last_visited_at, visit_count from chrome_history"
        " order by last_visited_at desc"
    ).fetchall()
    connection.close()
    return rows


def test_consent_is_off_by_default(tmp_path: Path) -> None:
    source = make_source(tmp_path, [("https://example.com/", "Example", 1, NOW)])
    database = tmp_path / "maxd.sqlite3"

    with pytest.raises(HistoryConsentError):
        import_history(source, "Default", database, now=NOW)

    assert not database.exists()
    assert "last 90 days" in HISTORY_CONSENT_WARNING


def test_import_refuses_while_chrome_runs(tmp_path: Path) -> None:
    source = make_source(tmp_path, [("https://example.com/", "Example", 1, NOW)])
    (source / "SingletonLock").symlink_to(f"testhost-{os.getpid()}")

    with pytest.raises(ChromeRunningError):
        import_history(source, "Default", tmp_path / "maxd.sqlite3", consent=True, now=NOW)


def test_import_strips_skips_and_reports_counts_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    recent = NOW - timedelta(days=2)
    source = make_source(
        tmp_path,
        [
            ("https://user:secret@example.com/page?token=abc#frag", CANARY, 3, recent),
            ("http://news.example.org:8080/story?utm=x", "News", 1, NOW - timedelta(days=89)),
            ("chrome://settings", "Settings", 5, NOW),
            ("file:///Users/owner/notes.txt", "Notes", 1, NOW),
            ("https://old.example.com/", "Old", 1, NOW - timedelta(days=91)),
        ],
    )
    database = tmp_path / "maxd.sqlite3"

    with caplog.at_level(logging.INFO):
        report = import_history(source, "Default", database, consent=True, now=NOW)

    assert (report.imported, report.skipped_non_web, report.skipped_too_old) == (2, 2, 1)
    assert report.skipped_over_cap == 0
    assert report.latest_visited_at == recent
    assert report.earliest_visited_at == NOW - timedelta(days=89)
    assert stored(database) == [
        ("https://example.com/page", CANARY, recent.isoformat(), 3),
        ("http://news.example.org:8080/story", "News", (NOW - timedelta(days=89)).isoformat(), 1),
    ]
    assert CANARY not in repr(report)
    assert CANARY not in caplog.text
    assert "example.com" not in caplog.text
    assert "imported=2" in caplog.text


def test_import_caps_at_the_most_recent_rows(tmp_path: Path) -> None:
    source = make_source(
        tmp_path,
        [
            (f"https://example.com/{day}", f"Day {day}", 1, NOW - timedelta(days=day))
            for day in range(4)
        ],
    )
    database = tmp_path / "maxd.sqlite3"

    report = import_history(source, "Default", database, consent=True, now=NOW, max_rows=2)

    assert (report.imported, report.skipped_over_cap) == (2, 2)
    assert [row[0] for row in stored(database)] == [
        "https://example.com/0",
        "https://example.com/1",
    ]


def test_reimport_replaces_the_snapshot(tmp_path: Path) -> None:
    database = tmp_path / "maxd.sqlite3"
    source = make_source(tmp_path, [("https://first.example.com/", "First", 1, NOW)])
    import_history(source, "Default", database, consent=True, now=NOW)

    source = make_source(tmp_path, [("https://second.example.com/", "Second", 2, NOW)])
    report = import_history(source, "Default", database, consent=True, now=NOW)

    assert report.imported == 1
    assert [row[0] for row in stored(database)] == ["https://second.example.com/"]


def test_import_without_history_raises(tmp_path: Path) -> None:
    (tmp_path / "chrome" / "Default").mkdir(parents=True)

    with pytest.raises(HistoryNotFoundError):
        import_history(tmp_path / "chrome", "Default", tmp_path / "db.sqlite3", consent=True)
