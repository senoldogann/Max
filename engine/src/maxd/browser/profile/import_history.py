"""Import the owner's Chrome history into the engine store (task 678).

History is sensitive, not secret: it stays out of the vault, is read
only with Chrome closed (the shared ``SingletonLock`` check), and only
on its own consent, off by default. There is no engine consent store
yet -- cookie import is library-only too -- so consent arrives as an
explicit argument the caller sets from its own tick, under
:data:`HISTORY_CONSENT_WARNING`. The stored address drops the query
string, fragment and any userinfo at import; a re-import replaces the
snapshot in one transaction. The report and the log carry counts
only, never a title or an address.
"""

import logging
import shutil
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import ClassVar, cast
from urllib.parse import urlsplit, urlunsplit

from maxd.browser.profile.holder import refuse_while_chrome_runs

_LOG = logging.getLogger(__name__)

#: The plain warning under the history consent tick, off by default.
HISTORY_CONSENT_WARNING = (
    "Max will keep a copy of the pages you visited in Chrome (titles and addresses, last "
    "90 days) on this Mac, so it can find a page again when you ask. When it searches, the "
    "matching titles and addresses are sent to the AI provider like other chat content. You "
    "can delete the copy at any time in Settings."
)
HISTORY_FILE_NAME = "History"
MAX_HISTORY_ROWS = 20_000
HISTORY_WINDOW_DAYS = 90
_CHROME_EPOCH = datetime(1601, 1, 1, tzinfo=UTC)


class HistoryImportError(Exception):
    """A history import failure with a stable machine-readable code."""

    code: ClassVar[str] = "history_import_error"


class HistoryConsentError(HistoryImportError):
    """History consent was not given, so nothing was read."""

    code: ClassVar[str] = "history_consent_missing"


class HistoryNotFoundError(HistoryImportError):
    """The source profile has no ``History`` file to import."""

    code: ClassVar[str] = "history_not_found"


@dataclass(frozen=True, slots=True)
class HistoryImportReport:
    """Counts and the imported date range; never a title or an address."""

    source_profile: str
    imported: int
    skipped_non_web: int
    skipped_too_old: int
    skipped_over_cap: int
    earliest_visited_at: datetime | None
    latest_visited_at: datetime | None
    imported_at: datetime


@dataclass(frozen=True, slots=True)
class _Row:
    url: str
    title: str
    last_visited_at: datetime
    visit_count: int


def _stored_url(raw: str) -> str | None:
    """Scheme, host and path of an http(s) address, else ``None``."""
    try:
        parts = urlsplit(raw)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host:
        return None
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc = f"{netloc}:{port}"
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "/", "", ""))


def _read_rows(history_file: Path) -> list[tuple[str, str, int, int]]:
    """The ``urls`` rows of a copy of ``history_file``, newest first."""
    with tempfile.TemporaryDirectory(prefix="max-history-") as folder:
        copy = Path(folder) / HISTORY_FILE_NAME
        shutil.copyfile(history_file, copy)
        with closing(sqlite3.connect(copy.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            rows = source.execute(
                "SELECT url, title, visit_count, last_visit_time FROM urls"
                " ORDER BY last_visit_time DESC"
            ).fetchall()
    return cast("list[tuple[str, str, int, int]]", rows)


def import_history(
    source_user_data_dir: Path,
    source_profile: str,
    database_path: Path,
    *,
    consent: bool = False,
    now: datetime | None = None,
    max_rows: int = MAX_HISTORY_ROWS,
) -> HistoryImportReport:
    """Replace the stored snapshot with ``source_profile``'s recent history.

    Refuses without ``consent``, while Chrome holds the source profile
    (:class:`~maxd.browser.profile.import_cookies.ChromeRunningError`),
    and when the profile has no ``History`` file. Keeps http(s) pages
    from the last 90 days, at most ``max_rows`` of the most recent.
    """
    if not consent:
        raise HistoryConsentError("history import needs its own consent tick first")
    refuse_while_chrome_runs(source_user_data_dir)
    history_file = source_user_data_dir / source_profile / HISTORY_FILE_NAME
    if not history_file.is_file():
        raise HistoryNotFoundError(f"no History file in source profile {source_profile!r}")
    imported_at = now or datetime.now(UTC)
    cutoff = imported_at - timedelta(days=HISTORY_WINDOW_DAYS)
    kept: list[_Row] = []
    skipped_non_web = skipped_too_old = skipped_over_cap = 0
    for raw_url, title, visit_count, chrome_time in _read_rows(history_file):
        url = _stored_url(raw_url or "")
        if url is None:
            skipped_non_web += 1
            continue
        visited = _CHROME_EPOCH + timedelta(microseconds=max(chrome_time or 0, 0))
        if visited < cutoff:
            skipped_too_old += 1
        elif len(kept) >= max_rows:
            skipped_over_cap += 1
        else:
            kept.append(_Row(url, title or "", visited, visit_count or 0))
    # Imported here, not at module level: ``maxd.store`` reaches ``maxd.live``,
    # which imports ``maxd.browser.driver``, whose launch module imports this
    # package, so a top-level import would close a cycle (task 555 merge).
    from maxd.store.db import connect, initialize_database

    initialize_database(database_path)
    with closing(connect(database_path)) as connection, connection:
        connection.execute("DELETE FROM chrome_history")
        connection.executemany(
            "INSERT INTO chrome_history"
            " (url, title, last_visited_at, visit_count, imported_at, source_profile)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    row.url,
                    row.title,
                    row.last_visited_at.isoformat(),
                    row.visit_count,
                    imported_at.isoformat(),
                    source_profile,
                )
                for row in kept
            ],
        )
    report = HistoryImportReport(
        source_profile=source_profile,
        imported=len(kept),
        skipped_non_web=skipped_non_web,
        skipped_too_old=skipped_too_old,
        skipped_over_cap=skipped_over_cap,
        earliest_visited_at=min((row.last_visited_at for row in kept), default=None),
        latest_visited_at=max((row.last_visited_at for row in kept), default=None),
        imported_at=imported_at,
    )
    _LOG.info(
        "chrome_history_import imported=%d skipped_non_web=%d skipped_too_old=%d"
        " skipped_over_cap=%d",
        report.imported,
        report.skipped_non_web,
        report.skipped_too_old,
        report.skipped_over_cap,
    )
    return report
