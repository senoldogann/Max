"""Device credentials and pending pairings, with hashes only at rest."""

import hashlib
import hmac
import secrets
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, cast

from maxd.settings import PushEnvironment
from maxd.store.db import connect, initialize_database
from maxd.store.device_status import ACTIVE_SQL, is_active

type DeviceKind = Literal["local", "paired"]
type Revocation = Literal["revoked", "not_found", "forbidden", "local"]
type _DeviceRow = tuple[int, str, DeviceKind, str, float | None, str | None, int, int, str | None]
_COLUMNS = (
    "id, name, kind, created_at, pending_until, tailscale_login, name_set_by_owner,"
    " proof_public_key IS NOT NULL, revoked_at"
)
PAIR_APPROVAL_SECONDS = 120


def hash_token(token: str) -> str:
    """Hash a device token for storage and comparison."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class PushTarget:
    """One active device's APNs token and the Apple environment it belongs to."""

    token: str
    environment: PushEnvironment


@dataclass(frozen=True, slots=True)
class Device:
    """One device row. ``revoked_at`` is the stored value, so a caller classifies the row
    through ``store/device_status.py`` and never assumes how it was fetched. Every query
    that builds one filters out revoked rows today; the gate does not rely on that."""

    id: int
    name: str
    kind: DeviceKind
    created_at: str
    pending_until: float | None
    tailscale_login: str | None
    name_set_by_owner: bool
    proof_key: bool
    revoked_at: str | None


def _device(row: _DeviceRow) -> Device:
    key, name, kind, created, pending, login, owner_named, proof, revoked = row
    return Device(key, name, kind, created, pending, login, bool(owner_named), bool(proof), revoked)


@dataclass(frozen=True, slots=True)
class DeviceTokenStore:
    """The devices table in the engine SQLite store."""

    database_path: Path

    def initialize(self) -> None:
        initialize_database(self.database_path)

    def create_device_token(self, name: str) -> str:
        """Create an active fixture or benchmark device, never a local credential."""
        self.initialize()
        token = secrets.token_urlsafe(32)
        with closing(connect(self.database_path)) as db, db:
            db.execute(
                "INSERT INTO devices (name, token_hash, created_at, kind)"
                " VALUES (?, ?, ?, 'paired')",
                (name, hash_token(token), datetime.now(UTC).isoformat()),
            )
        return token

    def replace_local_token(self, name: str) -> str:
        """Rotate the credential file's local identity; called only by ensure_local_token."""
        token, now = secrets.token_urlsafe(32), datetime.now(UTC).isoformat()
        with closing(connect(self.database_path)) as db, db:
            db.execute(
                "UPDATE devices SET revoked_at=?, proof_public_key=NULL"
                " WHERE kind='local' AND revoked_at IS NULL",
                (now,),
            )
            db.execute(
                "INSERT INTO devices (name, token_hash, created_at, kind)"
                " VALUES (?, ?, ?, 'local')",
                (name, hash_token(token), now),
            )
        return token

    def revoke_other_locals(self, keep_device_id: int) -> None:
        """Keep the credential-file identity and retire any pre-pairing local rows."""
        with closing(connect(self.database_path)) as db, db:
            db.execute(
                "UPDATE devices SET revoked_at=?, proof_public_key=NULL"
                " WHERE kind='local' AND revoked_at IS NULL AND id!=?",
                (datetime.now(UTC).isoformat(), keep_device_id),
            )

    def lookup(self, token: str) -> Device | None:
        """Resolve a credential by comparing it against every non-revoked row."""
        if not token:
            return None
        candidate = hash_token(token)
        with closing(connect(self.database_path)) as db:
            rows = cast(
                "list[tuple[_DeviceRow, str]]",
                [
                    (row[:-1], row[-1])
                    for row in db.execute(
                        f"SELECT {_COLUMNS}, token_hash FROM devices WHERE revoked_at IS NULL"
                    ).fetchall()
                ],
            )
        matched: Device | None = None
        for row, stored in rows:
            if hmac.compare_digest(stored, candidate):
                matched = _device(row)
        return matched

    def verify(self, token: str) -> bool:
        return self.device_id(token) is not None

    def device_id(self, token: str) -> int | None:
        device = self.lookup(token)
        if device is None or not is_active(device.pending_until, device.revoked_at):
            return None
        return device.id

    def active(self, device_id: int) -> bool:
        with closing(connect(self.database_path)) as db:
            return (
                db.execute(
                    f"SELECT 1 FROM devices WHERE id=? AND {ACTIVE_SQL}",
                    (device_id,),
                ).fetchone()
                is not None
            )

    def list_active(self) -> list[Device]:
        with closing(connect(self.database_path)) as db:
            rows = cast(
                "list[_DeviceRow]",
                db.execute(
                    f"SELECT {_COLUMNS} FROM devices WHERE {ACTIVE_SQL} ORDER BY id"
                ).fetchall(),
            )
        return [_device(row) for row in rows]

    def set_push_token(self, device_id: int, token: str, environment: PushEnvironment) -> bool:
        """Store the caller's APNs token; False when the device is not active.

        One Apple device token belongs to one phone, so once it is stored the
        same token is cleared from any other non-revoked row (a waiting one
        included) in the same transaction: a re-paired phone gets each push
        once. When nothing is stored, no other row changes.
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            row = connection.execute(
                "UPDATE devices SET push_token = ?, push_environment = ?"
                f" WHERE id = ? AND {ACTIVE_SQL} RETURNING id",
                (token, environment, device_id),
            ).fetchone()
            if row is not None:
                connection.execute(
                    "UPDATE devices SET push_token = NULL, push_environment = NULL"
                    " WHERE push_token = ? AND id != ? AND revoked_at IS NULL",
                    (token, device_id),
                )
        return row is not None

    def set_proof_key(self, device_id: int, proof_public_key: str) -> bool:
        """Store the caller's enrolled proof key; False when not active.

        Re-enrollment replaces the key: a biometric change invalidates
        the old one, so the device enrolls the new key the same way.
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            row = connection.execute(
                "UPDATE devices SET proof_public_key = ?"
                f" WHERE id = ? AND {ACTIVE_SQL} RETURNING id",
                (proof_public_key, device_id),
            ).fetchone()
        return row is not None

    def push_targets(self) -> list[PushTarget]:
        """Every active device that can receive a push, oldest row first."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[str, str]]",
                connection.execute(
                    "SELECT push_token, push_environment FROM devices"
                    " WHERE push_token IS NOT NULL AND push_environment IS NOT NULL"
                    f" AND {ACTIVE_SQL} ORDER BY id"
                ).fetchall(),
            )
        return [
            PushTarget(token, cast(PushEnvironment, environment)) for token, environment in rows
        ]

    def clear_push_token(self, token: str) -> None:
        """Forget a token Apple reported as unregistered."""
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "UPDATE devices SET push_token = NULL, push_environment = NULL"
                " WHERE push_token = ?",
                (token,),
            )

    def create_pending(
        self,
        name: str,
        login: str | None,
        now: datetime,
        approval_seconds: float,
        proof_public_key: str | None,
    ) -> tuple[int, str]:
        token = secrets.token_urlsafe(32)
        expires = now + timedelta(seconds=approval_seconds)
        with closing(connect(self.database_path)) as db, db:
            cursor = db.execute(
                "INSERT INTO devices (name, token_hash, created_at, kind, pending_until,"
                " tailscale_login, proof_public_key) VALUES (?, ?, ?, 'paired', ?, ?, ?)",
                (
                    name,
                    hash_token(token),
                    now.isoformat(),
                    expires.timestamp(),
                    login,
                    proof_public_key,
                ),
            )
            key = cursor.lastrowid
        if key is None:
            raise RuntimeError("Device could not be created")
        return key, token

    def expire(self, now: datetime) -> bool:
        with closing(connect(self.database_path)) as db, db:
            return (
                db.execute(
                    "UPDATE devices SET revoked_at=?, proof_public_key=NULL"
                    " WHERE revoked_at IS NULL AND pending_until<=?",
                    (now.isoformat(), now.timestamp()),
                ).rowcount
                > 0
            )

    def pending(self, now: datetime) -> list[Device]:
        with closing(connect(self.database_path)) as db:
            rows = cast(
                "list[_DeviceRow]",
                db.execute(
                    f"SELECT {_COLUMNS} FROM devices WHERE revoked_at IS NULL"
                    " AND pending_until>? ORDER BY id",
                    (now.timestamp(),),
                ).fetchall(),
            )
        return [_device(row) for row in rows]

    def decide(self, device_id: int, allow: bool, now: datetime) -> bool:
        self.expire(now)
        with closing(connect(self.database_path)) as db, db:
            # A denied pairing stores nothing: the key dies with the request.
            return (
                db.execute(
                    "UPDATE devices SET pending_until=NULL, revoked_at=?,"
                    " proof_public_key = CASE WHEN ? THEN proof_public_key ELSE NULL END"
                    " WHERE id=? AND kind='paired' AND revoked_at IS NULL AND pending_until>?",
                    (
                        None if allow else now.isoformat(),
                        1 if allow else 0,
                        device_id,
                        now.timestamp(),
                    ),
                ).rowcount
                == 1
            )

    def rename(self, device_id: int, name: str) -> bool:
        """Rename one active device and mark the name as the owner's.

        Any active device may be renamed, the local Mac included; the flag
        keeps startup from replacing an owner-chosen local name with the
        Mac's ComputerName. False when no such active device exists.
        """
        with closing(connect(self.database_path)) as db, db:
            return (
                db.execute(
                    f"UPDATE devices SET name=?, name_set_by_owner=1 WHERE id=? AND {ACTIVE_SQL}",
                    (name, device_id),
                ).rowcount
                == 1
            )

    def set_local_name(self, name: str) -> None:
        """Name the local device after this Mac, unless the owner renamed it."""
        with closing(connect(self.database_path)) as db, db:
            db.execute(
                "UPDATE devices SET name=? WHERE kind='local' AND revoked_at IS NULL"
                " AND name_set_by_owner=0",
                (name,),
            )

    def revoke(self, caller: Device, target: int, now: datetime) -> Revocation:
        """Revoke ``target`` (a waiting row included) and kill its proof key.

        A new code path that revokes a device that may hold open streams must
        also call ``DeviceSessions.revoke``; today only ``DELETE
        /v1/devices/{id}`` can, and it does.
        """
        if caller.kind != "local" and caller.id != target:
            return "forbidden"
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = cast(
                "tuple[DeviceKind] | None",
                db.execute(
                    "SELECT kind FROM devices WHERE id=? AND revoked_at IS NULL", (target,)
                ).fetchone(),
            )
            if row is None:
                return "not_found"
            if row[0] == "local":
                return "local"
            # Revoking a device kills its proof key in the same transaction.
            _ = db.execute(
                "UPDATE devices SET revoked_at=?, proof_public_key=NULL WHERE id=?",
                (now.isoformat(), target),
            )
            return "revoked"
