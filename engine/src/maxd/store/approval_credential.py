"""Which credential may decide one pending approval (task 215).

``docs/device-proof.md`` section 4: an allow from a device with an
enrolled proof key needs a device proof over target
``approval:{id}``, old ``pending``, new ``allowed``. A deny tightens
and never needs proof, and a device with no key decides by bearer.
"""

import sqlite3
from typing import cast

from maxd.approvals.types import DecidedCredentialKind
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof


def decision_credential(
    db: sqlite3.Connection,
    approval_id: str,
    allow: bool,
    device_id: int,
    proof: DeviceProof | None,
) -> DecidedCredentialKind | None:
    """Check, and for a proved allow consume, the credential deciding an approval.

    Call inside the BEGIN IMMEDIATE transaction that writes the
    decision. None when the approval is no longer pending, its run
    ended, or the device is revoked, still pending or gone: nothing is
    checked or consumed then. Otherwise the kind to record:
    ``device_proof`` after the proof verifies and its challenge is
    consumed, ``bearer`` for a deny (any proof sent with it is ignored,
    never consumed) or for an allow from a device with no key. An
    allow from a device with a key and no valid proof raises
    ``DeviceProofError`` and consumes nothing.
    """
    pending = db.execute(
        "SELECT 1 FROM approvals WHERE id=? AND status='pending'"
        " AND EXISTS (SELECT 1 FROM runs WHERE id=approvals.run_id AND status='running')",
        (approval_id,),
    ).fetchone()
    device = cast(
        "tuple[int] | None",
        db.execute(
            "SELECT proof_public_key IS NOT NULL FROM devices"
            " WHERE id=? AND revoked_at IS NULL AND pending_until IS NULL",
            (device_id,),
        ).fetchone(),
    )
    if pending is None or device is None:
        return None
    if not allow or not device[0]:
        return "bearer"
    if proof is None:
        raise DeviceProofError("approving needs device proof")
    verify_and_consume_proof(
        db, proof, f"approval:{approval_id}", "pending", "allowed", "none", "approval_decision"
    )
    return "device_proof"
