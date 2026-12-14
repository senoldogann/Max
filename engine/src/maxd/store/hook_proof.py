"""Prove a hook secret rotation on a Full Auto schedule.

A hook secret arms a remote trigger that lives in third-party systems
(CI secrets, Shortcuts). On a Full Auto schedule that is a loosening
like creating or editing one (``docs/device-proof.md`` section 4), so
it needs a ``hook_secret`` proof: target ``schedule:{id}``, old
``none``, new ``hook_secret``, revision ``none``. An Ask Risky
schedule rotates by bearer; a proof sent with it is still verified
and consumed, so it cannot stay valid and arm the hook again after a
switch to Full Auto (review-511-r2 finding 3).
"""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import cast

from maxd.store.db import connect
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof

HOOK_SECRET_PURPOSE = "hook_secret"


def hook_secret_proof_target(schedule_id: str) -> str:
    """The proof target for arming a schedule's hook: ``schedule:{id}``."""
    return f"schedule:{schedule_id}"


def prove_hook_rotation(path: Path, schedule_id: str, proof: DeviceProof | None) -> bool:
    """Check (and consume) the proof a rotation needs; False when no schedule.

    The mode read, the challenge consumption and the verdict share one
    BEGIN IMMEDIATE transaction. Raises ``DeviceProofError`` when the
    schedule is Full Auto and the proof is missing or does not verify;
    then nothing is consumed.
    """
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        return _prove(db, schedule_id, proof)


def _prove(db: sqlite3.Connection, schedule_id: str, proof: DeviceProof | None) -> bool:
    row = cast(
        "tuple[str] | None",
        db.execute("SELECT approval_mode FROM schedules WHERE id=?", (schedule_id,)).fetchone(),
    )
    if row is None:
        return False
    if proof is None:
        if row[0] == "full_auto":
            raise DeviceProofError("arming a full_auto hook needs device proof")
        return True
    verify_and_consume_proof(
        db,
        proof,
        hook_secret_proof_target(schedule_id),
        "none",
        HOOK_SECRET_PURPOSE,
        "none",
        HOOK_SECRET_PURPOSE,
    )
    return True
