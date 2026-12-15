"""Chrome history consent, import and delete routes (tasks 678, 680).

The tick is its own, off by default, and only the Mac's local device
may flip it or import; any active device may read the counts-only
status or delete the snapshot, as it may export the owner's data.
The source is fixed server-side to the owner's Chrome user data
directory and a profile chosen here, never from the client. Turning
consent off keeps the imported rows; deleting removes every row and
turns the tick off, so history returns only on a fresh tick and
import. Answers carry counts and dates only, never a title or address.
"""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict

from maxd.api.auth import require_local_device
from maxd.browser.profile.import_cookies import ChromeRunningError
from maxd.browser.profile.import_history import (
    HISTORY_FILE_NAME,
    HistoryConsentError,
    HistoryImportError,
    HistoryNotFoundError,
    import_history,
)
from maxd.browser.profile.local_state import list_source_profiles
from maxd.settings import Settings
from maxd.store.db import connect, initialize_database
from maxd.store.tokens import Device

#: The owner's Chrome user data directory; fixed, never client-chosen.
CHROME_USER_DATA_DIR = Path.home() / "Library/Application Support/Google/Chrome"
_PRIVATE = {"Cache-Control": "no-store"}
_LOCAL = Annotated[Device, Depends(require_local_device)]


class ChromeHistoryStatusOut(BaseModel):
    """The tick and the snapshot's size; counts and a date only."""

    consent: bool
    imported_count: int
    imported_at: datetime | None


class ChromeHistoryConsentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class ChromeHistoryImportOut(BaseModel):
    """One import's counts and date range; never a title or address."""

    imported: int
    skipped_non_web: int
    skipped_too_old: int
    skipped_over_cap: int
    earliest_visited_at: datetime | None
    latest_visited_at: datetime | None
    imported_at: datetime


def _status(database_path: Path) -> ChromeHistoryStatusOut:
    initialize_database(database_path)
    with closing(connect(database_path)) as connection:
        row = cast(
            "tuple[int | None, int, str | None]",
            connection.execute(
                "SELECT (SELECT enabled FROM chrome_history_consent WHERE id = 1),"
                " COUNT(*), MAX(imported_at) FROM chrome_history"
            ).fetchone(),
        )
    return ChromeHistoryStatusOut(
        consent=bool(row[0]),
        imported_count=row[1],
        imported_at=datetime.fromisoformat(row[2]) if row[2] else None,
    )


def _set_consent(database_path: Path, enabled: bool) -> ChromeHistoryStatusOut:
    initialize_database(database_path)
    with closing(connect(database_path)) as connection, connection:
        connection.execute(
            "INSERT INTO chrome_history_consent (id, enabled, updated_at) VALUES (1, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET enabled = excluded.enabled,"
            " updated_at = excluded.updated_at",
            (int(enabled), datetime.now(UTC).isoformat()),
        )
    return _status(database_path)


def _delete(database_path: Path) -> ChromeHistoryStatusOut:
    initialize_database(database_path)
    with closing(connect(database_path)) as connection, connection:
        connection.execute("DELETE FROM chrome_history")
        connection.execute(
            "INSERT INTO chrome_history_consent (id, enabled, updated_at) VALUES (1, 0, ?)"
            " ON CONFLICT(id) DO UPDATE SET enabled = 0, updated_at = excluded.updated_at",
            (datetime.now(UTC).isoformat(),),
        )
    return _status(database_path)


def _source_profile(user_data_dir: Path) -> str:
    """``Default`` when it has a ``History`` file, else the first listed
    profile that does; profile names stay inside the user data dir."""
    if (user_data_dir / "Default" / HISTORY_FILE_NAME).is_file():
        return "Default"
    try:
        profiles = list_source_profiles(user_data_dir)
    except (OSError, ValueError, json.JSONDecodeError):
        profiles = ()
    for profile in profiles:
        name = profile.directory_name
        if (
            name
            and "/" not in name
            and name not in (".", "..")
            and (user_data_dir / name / HISTORY_FILE_NAME).is_file()
        ):
            return name
    raise HistoryNotFoundError("no Chrome profile with a History file")


def _refused(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status, detail={"code": code, "error": message}, headers=_PRIVATE
    )


def _import(settings: Settings) -> ChromeHistoryImportOut:
    if not _status(settings.database_path).consent:
        raise HistoryConsentError("history import needs its own consent tick first")
    report = import_history(
        CHROME_USER_DATA_DIR,
        _source_profile(CHROME_USER_DATA_DIR),
        settings.database_path,
        consent=True,
    )
    return ChromeHistoryImportOut(
        imported=report.imported,
        skipped_non_web=report.skipped_non_web,
        skipped_too_old=report.skipped_too_old,
        skipped_over_cap=report.skipped_over_cap,
        earliest_visited_at=report.earliest_visited_at,
        latest_visited_at=report.latest_visited_at,
        imported_at=report.imported_at,
    )


def register_chrome_history(router: APIRouter, settings: Settings) -> None:
    """Mount the status, consent, import and delete routes (``chrome_history``).

    Plain ``def`` handlers: the store reads and the import's file work
    run on FastAPI's thread pool, never the event loop.
    """

    @router.get("/v1/privacy/chrome-history")
    def chrome_history_status(response: Response) -> ChromeHistoryStatusOut:
        response.headers.update(_PRIVATE)
        return _status(settings.database_path)

    @router.delete("/v1/privacy/chrome-history")
    def delete_chrome_history(response: Response) -> ChromeHistoryStatusOut:
        response.headers.update(_PRIVATE)
        return _delete(settings.database_path)

    @router.put("/v1/privacy/chrome-history/consent")
    def set_chrome_history_consent(
        body: ChromeHistoryConsentBody, response: Response, _local: _LOCAL
    ) -> ChromeHistoryStatusOut:
        response.headers.update(_PRIVATE)
        return _set_consent(settings.database_path, body.enabled)

    @router.post("/v1/privacy/chrome-history/import")
    def import_chrome_history(response: Response, _local: _LOCAL) -> ChromeHistoryImportOut:
        response.headers.update(_PRIVATE)
        try:
            return _import(settings)
        except HistoryConsentError as error:
            raise _refused(403, error.code, "Turn on Chrome history first.") from None
        except ChromeRunningError as error:
            raise _refused(409, error.code, "Quit Chrome and try again.") from None
        except HistoryNotFoundError as error:
            raise _refused(404, error.code, "No Chrome history was found on this Mac.") from None
        except (HistoryImportError, sqlite3.Error, OSError) as error:
            code = error.code if isinstance(error, HistoryImportError) else "history_unreadable"
            raise _refused(422, code, "Chrome history could not be read.") from None
