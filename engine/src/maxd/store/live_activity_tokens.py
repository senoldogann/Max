"""Live Activity tokens, kept apart from the alert token; never logged.
Nothing sends with them yet; the notifier wiring is a later slice."""

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.settings import PushEnvironment
from maxd.store.db import connect, initialize_database
from maxd.store.device_status import ACTIVE_SQL


@dataclass(frozen=True, slots=True)
class LiveActivityTarget:
    """One token an activity push goes to, with its Apple environment."""

    device_id: int
    token: str
    environment: PushEnvironment


@dataclass(frozen=True, slots=True)
class LiveActivityRow:
    """One activity's update token on one device, for one run."""

    device_id: int
    run_id: str
    token: str
    environment: PushEnvironment


@dataclass(frozen=True, slots=True)
class LiveActivityTokenStore:
    """The Live Activity token columns and table in the engine store."""

    database_path: Path

    def set_start_token(self, device_id: int, token: str, environment: PushEnvironment) -> bool:
        """Store the caller's push-to-start token; False when not active.
        One token belongs to one phone: it is cleared from any other
        non-revoked row in the same transaction."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            row = connection.execute(
                "UPDATE devices SET live_activity_start_token = ?,"
                " live_activity_environment = ?"
                f" WHERE id = ? AND {ACTIVE_SQL} RETURNING id",
                (token, environment, device_id),
            ).fetchone()
            if row is not None:
                connection.execute(
                    "UPDATE devices SET live_activity_start_token = NULL,"
                    " live_activity_environment = NULL"
                    " WHERE live_activity_start_token = ? AND id != ?"
                    " AND revoked_at IS NULL",
                    (token, device_id),
                )
        return row is not None

    def clear_start_token(self, device_id: int) -> bool:
        """Forget the caller's push-to-start token (activities off)."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            row = connection.execute(
                "UPDATE devices SET live_activity_start_token = NULL,"
                " live_activity_environment = NULL"
                f" WHERE id = ? AND {ACTIVE_SQL} RETURNING id",
                (device_id,),
            ).fetchone()
        return row is not None

    def start_targets(self) -> list[LiveActivityTarget]:
        """Every active device a push can start an activity on, oldest first."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[int, str, str]]",
                connection.execute(
                    "SELECT id, live_activity_start_token, live_activity_environment"
                    " FROM devices WHERE live_activity_start_token IS NOT NULL"
                    " AND live_activity_environment IS NOT NULL"
                    f" AND {ACTIVE_SQL} ORDER BY id"
                ).fetchall(),
            )
        return [_target(row) for row in rows]

    def forget_start_token(self, token: str) -> None:
        """Forget a start token Apple reported as unregistered."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "UPDATE devices SET live_activity_start_token = NULL,"
                " live_activity_environment = NULL"
                " WHERE live_activity_start_token = ?",
                (token,),
            )

    def set_activity_token(
        self, device_id: int, run_id: str, token: str, environment: PushEnvironment
    ) -> bool:
        """Store one activity's update token; False when the device is not
        active or the run is unknown. The latest token for the activity
        wins (it can rotate), and the same token leaves any other row."""
        initialize_database(self.database_path)
        now = datetime.now(UTC).isoformat()
        with closing(connect(self.database_path)) as connection, connection:
            row = connection.execute(
                "INSERT INTO live_activities"
                " (device_id, run_id, update_token, environment, updated_at)"
                " SELECT ?, ?, ?, ?, ? WHERE EXISTS"
                f" (SELECT 1 FROM devices WHERE id = ? AND {ACTIVE_SQL})"
                " AND EXISTS (SELECT 1 FROM runs WHERE id = ?)"
                " ON CONFLICT (device_id, run_id) DO UPDATE SET"
                " update_token = excluded.update_token,"
                " environment = excluded.environment, updated_at = excluded.updated_at"
                " RETURNING device_id",
                (device_id, run_id, token, environment, now, device_id, run_id),
            ).fetchone()
            if row is not None:
                connection.execute(
                    "DELETE FROM live_activities WHERE update_token = ?"
                    " AND NOT (device_id = ? AND run_id = ?)",
                    (token, device_id, run_id),
                )
        return row is not None

    def activity_targets(self, run_id: str) -> list[LiveActivityTarget]:
        """The update tokens of one run's activities on active devices."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[int, str, str]]",
                connection.execute(
                    "SELECT live_activities.device_id, update_token, environment"
                    " FROM live_activities JOIN devices"
                    " ON devices.id = live_activities.device_id"
                    f" WHERE run_id = ? AND {ACTIVE_SQL} ORDER BY device_id",
                    (run_id,),
                ).fetchall(),
            )
        return [_target(row) for row in rows]

    def activity_rows(self) -> list[LiveActivityRow]:
        """Every activity row on an active device, by device then run.

        Active only: a revoked or pending device receives no update or
        end push, and a row vanishing from this list is how the planner
        learns to forget it. Rows nobody sent to on a since-inactive
        device are invisible here; ``prune_inactive_activities`` owns
        those.
        """
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[int, str, str, str]]",
                connection.execute(
                    "SELECT live_activities.device_id, run_id, update_token, environment"
                    " FROM live_activities JOIN devices"
                    " ON devices.id = live_activities.device_id"
                    f" WHERE {ACTIVE_SQL} ORDER BY device_id, run_id"
                ).fetchall(),
            )
        return [
            LiveActivityRow(device_id, run_id, token, cast(PushEnvironment, environment))
            for device_id, run_id, token, environment in rows
        ]

    def delete_activity(self, device_id: int, run_id: str) -> None:
        """Delete one activity row by its pair, not its token: rotation
        may have replaced the token a push went to, and the row must
        still go."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "DELETE FROM live_activities WHERE device_id = ? AND run_id = ?",
                (device_id, run_id),
            )

    def prune_inactive_activities(self) -> int:
        """Delete activity rows on devices that are no longer active;
        returns how many went. The only path that removes inactive
        rows nobody sent to."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            cursor = connection.execute(
                "DELETE FROM live_activities WHERE device_id IN"
                f" (SELECT id FROM devices WHERE NOT {ACTIVE_SQL})"
            )
        return cursor.rowcount

    def forget_activity_token(self, token: str) -> None:
        """Forget an update token Apple reported as unregistered."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("DELETE FROM live_activities WHERE update_token = ?", (token,))


def _target(row: tuple[int, str, str]) -> LiveActivityTarget:
    device_id, token, environment = row
    return LiveActivityTarget(device_id, token, cast(PushEnvironment, environment))
