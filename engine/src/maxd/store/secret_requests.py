"""Secret-request rows and their SSE events change in one transaction.

The ``secret_requests`` table (migration 25) has no value column by
design: the secret the owner types never reaches SQLite, a run event
or a log. A save is proved like an approval allow (task 215): a
device with an enrolled proof key signs target
``secret_request:{id}``, old ``pending``, new ``saved``, purpose
``secret_save``; once any device has a key, a keyless paired device
cannot save; the keyless local device still saves by bearer. A cancel
tightens and never needs proof.
"""

import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.approvals.types import DecidedCredentialKind
from maxd.providers.events import event_to_dict
from maxd.secret_requests.types import (
    SecretRequest,
    SecretRequested,
    SecretRequestInput,
    SecretRequestStatus,
    SecretResolved,
    kind_of,
    status_of,
)
from maxd.store.approval_credential import (
    DeviceKeyRequiredError,
    any_proof_key_registered,
)
from maxd.store.db import connect
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof
from maxd.store.device_status import ACTIVE_SQL
from maxd.store.run_wake import notify_run_changed
from maxd.store.tokens import DeviceKind

_COLUMNS = (
    "id, run_id, label, reason, site, kind, status, entry_ref,"
    " created_at, decided_at, decided_by_device, decided_credential_kind"
)
_Row = tuple[
    str,
    str,
    str,
    str,
    str,
    str,
    str,
    str | None,
    str,
    str | None,
    int | None,
    DecidedCredentialKind | None,
]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _from_row(row: _Row, conversation_id: str | None = None) -> SecretRequest:
    return SecretRequest(
        id=row[0],
        run_id=row[1],
        label=row[2],
        reason=row[3],
        site=row[4],
        kind=kind_of(row[5]),
        status=status_of(row[6]),
        entry_ref=row[7],
        created_at=row[8],
        decided_at=row[9],
        decided_by_device=row[10],
        decided_credential_kind=row[11],
        conversation_id=conversation_id,
    )


def _append(
    db: sqlite3.Connection, run_id: str, event: SecretRequested | SecretResolved, now: str
) -> None:
    data = event_to_dict(event)
    db.execute(
        "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, ?, ?, ?)",
        (run_id, data["type"], json.dumps(data), now),
    )


def expire_run_secret_requests(db: sqlite3.Connection, run_id: str, now: str) -> None:
    """Expire a run's pending secret cards inside the caller's transaction."""
    pending = cast(
        list[tuple[str]],
        db.execute(
            "UPDATE secret_requests SET status='expired', decided_at=?"
            " WHERE run_id=? AND status='pending' RETURNING id",
            (now, run_id),
        ).fetchall(),
    )
    for (request_id,) in pending:
        _append(db, run_id, SecretResolved(request_id, "expired"), now)


def _active_device(db: sqlite3.Connection, device_id: int) -> tuple[bool, DeviceKind] | None:
    row = cast(
        "tuple[int, DeviceKind] | None",
        db.execute(
            f"SELECT proof_public_key IS NOT NULL, kind FROM devices WHERE id=? AND {ACTIVE_SQL}",
            (device_id,),
        ).fetchone(),
    )
    if row is None:
        return None
    return bool(row[0]), row[1]


@dataclass(frozen=True, slots=True)
class SecretRequestStore:
    database_path: Path

    def open(self, request: SecretRequestInput) -> SecretRequest | None:
        """Open one pending card, or None when the run may not ask now.

        Only a running run asks, and one card at a time: a pending
        secret card or a pending approval for the same run refuses a
        second question, so the owner never faces two cards at once.
        """
        now = _now()
        key = uuid4().hex
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            live = db.execute(
                "SELECT 1 FROM runs WHERE id=? AND status='running'", (request.run_id,)
            ).fetchone()
            busy = db.execute(
                "SELECT 1 FROM secret_requests WHERE run_id=? AND status='pending'"
                " UNION ALL SELECT 1 FROM approvals WHERE run_id=? AND status='pending'"
                " LIMIT 1",
                (request.run_id, request.run_id),
            ).fetchone()
            if live is None or busy is not None:
                return None
            db.execute(
                "INSERT INTO secret_requests"
                " (id, run_id, label, reason, site, kind, status, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
                (
                    key,
                    request.run_id,
                    request.label,
                    request.reason,
                    request.site,
                    request.kind,
                    now,
                ),
            )
            _append(
                db,
                request.run_id,
                SecretRequested(key, request.label, request.reason, request.site, request.kind),
                now,
            )
            row = cast(
                _Row,
                db.execute(f"SELECT {_COLUMNS} FROM secret_requests WHERE id=?", (key,)).fetchone(),
            )
        notify_run_changed(self.database_path, request.run_id)
        return _from_row(row)

    def list(self, statuses: Sequence[SecretRequestStatus], limit: int) -> list[SecretRequest]:
        """The newest requests in any of these statuses first, with the
        run's conversation so the apps can name the chat."""
        wanted = list(dict.fromkeys(statuses))
        if not wanted:
            return []
        placeholders = ", ".join("?" for _ in wanted)
        with closing(connect(self.database_path)) as db:
            rows = cast(
                list[tuple[*_Row, str]],
                db.execute(
                    f"SELECT s.{', s.'.join(_COLUMNS.split(', '))}, r.conversation_id"
                    " FROM secret_requests s JOIN runs r ON r.id = s.run_id"
                    f" WHERE s.status IN ({placeholders})"
                    " ORDER BY s.created_at DESC, s.id DESC LIMIT ?",
                    (*wanted, limit),
                ).fetchall(),
            )
        return [_from_row(row[:12], row[12]) for row in rows]

    def begin_save(
        self, request_id: str, device_id: int, proof: DeviceProof | None
    ) -> tuple[SecretRequest, DecidedCredentialKind] | None:
        """Prove a save may proceed, consuming the proof challenge.

        None when the request is no longer pending, its run ended, or
        the device is gone: nothing is checked or consumed then. The
        row stays pending until ``complete_save``; a vault refusal
        between the two leaves the card up for a retry (with a fresh
        challenge) or a cancel. A save that needs a proof it does not
        carry raises ``DeviceProofError`` or ``DeviceKeyRequiredError``
        and consumes nothing.
        """
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = cast(
                _Row | None,
                db.execute(
                    f"SELECT {_COLUMNS} FROM secret_requests WHERE id=? AND status='pending'"
                    " AND EXISTS (SELECT 1 FROM runs"
                    " WHERE id=secret_requests.run_id AND status='running')",
                    (request_id,),
                ).fetchone(),
            )
            device = _active_device(db, device_id)
            if row is None or device is None:
                return None
            has_key, kind = device
            if not has_key:
                if kind == "paired" and any_proof_key_registered(db):
                    raise DeviceKeyRequiredError("saving needs a device with a proof key")
                return _from_row(row), "bearer"
            if proof is None:
                raise DeviceProofError("saving needs device proof")
            verify_and_consume_proof(
                db, proof, f"secret_request:{request_id}", "pending", "saved", "none", "secret_save"
            )
            return _from_row(row), "device_proof"

    def complete_save(
        self,
        request_id: str,
        device_id: int,
        credential_kind: DecidedCredentialKind,
        entry_ref: str,
    ) -> SecretRequest | None:
        """Mark a proved save saved, with the seam's entry ref.

        None when the card expired or was cancelled while the seam
        stored the value; the entry then sits in the vault unreferenced
        by the model, which never learns its ref.
        """
        now = _now()
        with closing(connect(self.database_path)) as db, db:
            row = cast(
                _Row | None,
                db.execute(
                    "UPDATE secret_requests SET status='saved', entry_ref=?, decided_at=?,"
                    " decided_by_device=?, decided_credential_kind=?"
                    f" WHERE id=? AND status='pending' RETURNING {_COLUMNS}",
                    (entry_ref, now, device_id, credential_kind, request_id),
                ).fetchone(),
            )
            if row is not None:
                _append(db, row[1], SecretResolved(request_id, "saved", entry_ref), now)
        if row is None:
            return None
        notify_run_changed(self.database_path, row[1])
        return _from_row(row)

    def record_expired_save(
        self,
        request_id: str,
        run_id: str,
        device_id: int,
        credential_kind: DecidedCredentialKind,
        entry_ref: str,
    ) -> SecretRequest | None:
        """Receipt an admitted Save after expiry, without changing run history.

        The broker owns the proved Save and calls only after teardown.
        Never revive a pending or explicitly cancelled card, recreate an
        erased row, or publish the ref to the run.
        """
        with closing(connect(self.database_path)) as db, db:
            row = cast(
                _Row | None,
                db.execute(
                    "UPDATE secret_requests SET status='saved', entry_ref=?, decided_at=?,"
                    " decided_by_device=?, decided_credential_kind=?"
                    f" WHERE id=? AND run_id=? AND status='expired' AND entry_ref IS NULL"
                    f" RETURNING {_COLUMNS}",
                    (entry_ref, _now(), device_id, credential_kind, request_id, run_id),
                ).fetchone(),
            )
        return _from_row(row) if row is not None else None

    def cancel(self, request_id: str, device_id: int) -> SecretRequest | None:
        """Cancel one pending card. Tightening: bearer alone, any active device."""
        now = _now()
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if _active_device(db, device_id) is None:
                return None
            row = cast(
                _Row | None,
                db.execute(
                    "UPDATE secret_requests SET status='cancelled', decided_at=?,"
                    " decided_by_device=?, decided_credential_kind='bearer'"
                    f" WHERE id=? AND status='pending' RETURNING {_COLUMNS}",
                    (now, device_id, request_id),
                ).fetchone(),
            )
            if row is not None:
                _append(db, row[1], SecretResolved(request_id, "cancelled"), now)
        if row is None:
            return None
        notify_run_changed(self.database_path, row[1])
        return _from_row(row)

    def expire(self, request_id: str) -> None:
        now = _now()
        with closing(connect(self.database_path)) as db, db:
            row = cast(
                tuple[str] | None,
                db.execute(
                    "UPDATE secret_requests SET status='expired', decided_at=?"
                    " WHERE id=? AND status='pending' RETURNING run_id",
                    (now, request_id),
                ).fetchone(),
            )
            if row is not None:
                _append(db, row[0], SecretResolved(request_id, "expired"), now)
        if row is not None:
            notify_run_changed(self.database_path, row[0])

    def expire_run(self, run_id: str) -> None:
        with closing(connect(self.database_path)) as db, db:
            expire_run_secret_requests(db, run_id, _now())
        notify_run_changed(self.database_path, run_id)
