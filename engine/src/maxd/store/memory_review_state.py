"""Persisted memory-review state: cooldown, loose set, daily count (546).

The tables are slice 1's migration (``memory_review_state`` singleton +
``memory_review_days``); this accessor is slice 3's. Two slice-1 review
obligations live here: the migration seeded ``last_finished_at`` at
install time while the old tidy kept finishing until the trigger
switch, so reads refresh it to ``max(stored, latest_tidy_finish)``
(never moving the cooldown backwards); and erase deletes the singleton
row outright, so every read/reserve re-creates it with
``INSERT OR IGNORE`` instead of assuming the seeded row exists.

The daily count is reserved at pass start and a crash or launch
failure does not refund it (anti-loop). ``release`` exists only for a
dispatch that provably never started (the launcher returned ``None``
or refused while closing): that pass consumed nothing, so the count
and the loose fingerprint go back. ``last_finished_at`` stamps on any
finish — done, failed, cancelled, timed out — so the cooldown runs
from the finish, as the tidy's did.
"""

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.store.db import connect

_INSERT_SINGLETON = (
    "INSERT OR IGNORE INTO memory_review_state (id, last_finished_at, loose_fingerprint)"
    " VALUES (1, NULL, NULL)"
)


def _parse(stamp: str | None) -> datetime | None:
    if stamp is None:
        return None
    parsed = datetime.fromisoformat(stamp)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class ReviewState:
    """What one decision reads: cooldown anchor, reviewed loose set,
    and passes already started on the owner-local day of ``now``."""

    last_finished_at: datetime | None
    loose_fingerprint: str | None
    passes_today: int


@dataclass(frozen=True, slots=True)
class ReviewReservation:
    """One reserved pass, enough to release it if it never started."""

    day: str
    previous_loose: str | None


class MemoryReviewStateStore:
    """The review tables in the engine database at ``path``."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def read(self, now: datetime, *, tidy_last_finished: datetime | None = None) -> ReviewState:
        """State for a decision at ``now``, refreshing the cooldown
        anchor from the last tidy finish when that is later."""
        day = now.astimezone().date().isoformat()
        with closing(connect(self._path)) as db, db:
            db.execute(_INSERT_SINGLETON)
            row = db.execute(
                "SELECT last_finished_at, loose_fingerprint FROM memory_review_state WHERE id = 1"
            ).fetchone()
            last_finished = _parse(row[0])
            if tidy_last_finished is not None and (
                last_finished is None or tidy_last_finished > last_finished
            ):
                last_finished = tidy_last_finished
                db.execute(
                    "UPDATE memory_review_state SET last_finished_at = ? WHERE id = 1",
                    (tidy_last_finished.isoformat(),),
                )
            passes = db.execute(
                "SELECT passes FROM memory_review_days WHERE day = ?", (day,)
            ).fetchone()
        return ReviewState(last_finished, row[1], int(passes[0]) if passes else 0)

    def reserve(
        self, now: datetime, loose_fingerprint: str | None, daily_limit: int
    ) -> ReviewReservation | None:
        """Count one pass starting at ``now``; ``None`` at the cap.

        The cap check and the increment are one immediate transaction,
        so two triggers cannot both take the last slot. A non-``None``
        fingerprint replaces the stored one (the pass reviews that
        loose set, whatever its reason); ``None`` leaves it standing.
        """
        day = now.astimezone().date().isoformat()
        with closing(connect(self._path)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(_INSERT_SINGLETON)
                previous = db.execute(
                    "SELECT loose_fingerprint FROM memory_review_state WHERE id = 1"
                ).fetchone()[0]
                row = db.execute(
                    "SELECT passes FROM memory_review_days WHERE day = ?", (day,)
                ).fetchone()
                if row is not None and int(row[0]) >= daily_limit:
                    db.rollback()
                    return None
                db.execute(
                    "INSERT INTO memory_review_days (day, passes, updated_at)"
                    " VALUES (?, 1, ?)"
                    " ON CONFLICT(day) DO UPDATE SET passes = passes + 1,"
                    " updated_at = excluded.updated_at",
                    (day, now.isoformat()),
                )
                if loose_fingerprint is not None:
                    db.execute(
                        "UPDATE memory_review_state SET loose_fingerprint = ? WHERE id = 1",
                        (loose_fingerprint,),
                    )
                # Day rows are tiny; prune opportunistically past a month.
                db.execute(
                    "DELETE FROM memory_review_days WHERE day < ?",
                    ((now.astimezone().date() - timedelta(days=31)).isoformat(),),
                )
                db.commit()
            except BaseException:
                db.rollback()
                raise
        return ReviewReservation(day, previous)

    def release(self, reservation: ReviewReservation) -> None:
        """Give back a reservation whose pass provably never started."""
        with closing(connect(self._path)) as db, db:
            db.execute(_INSERT_SINGLETON)
            db.execute(
                "UPDATE memory_review_days SET passes = MAX(passes - 1, 0) WHERE day = ?",
                (reservation.day,),
            )
            db.execute(
                "UPDATE memory_review_state SET loose_fingerprint = ? WHERE id = 1",
                (reservation.previous_loose,),
            )

    def finish(self, now: datetime) -> None:
        """Stamp the cooldown anchor at a pass finish, never backwards."""
        with closing(connect(self._path)) as db, db:
            db.execute(_INSERT_SINGLETON)
            row = db.execute(
                "SELECT last_finished_at FROM memory_review_state WHERE id = 1"
            ).fetchone()
            current = _parse(row[0])
            if current is None or now > current:
                db.execute(
                    "UPDATE memory_review_state SET last_finished_at = ? WHERE id = 1",
                    (now.isoformat(),),
                )


__all__ = ["MemoryReviewStateStore", "ReviewReservation", "ReviewState"]
