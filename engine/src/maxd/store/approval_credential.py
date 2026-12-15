"""Which credential may decide one pending approval (tasks 215 and 279).

``docs/device-proof.md`` section 4: an allow from a device with an
enrolled proof key needs a device proof over target
``approval:{id}``, old ``pending``, new ``allowed``. Once any active
device has a proof key, a paired device without one cannot allow at
all, so a stolen bearer alone never approves. A deny tightens and never
needs proof. The local device (the Mac's own token) without a key still
allows by bearer: its token can enroll a key at will, so refusing it
would add no protection.
"""

import sqlite3
from typing import cast

from maxd.approvals.types import DecidedCredentialKind
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof
from maxd.store.device_status import ACTIVE_SQL
from maxd.store.site_rules import SiteRule
from maxd.store.tokens import DeviceKind


class DeviceKeyRequiredError(RuntimeError):
    """A keyless paired device tried to allow while some device has a proof key."""


def any_proof_key_registered(db: sqlite3.Connection) -> bool:
    """Whether any active (not revoked, not pending) device has a proof key."""
    row = db.execute(
        f"SELECT 1 FROM devices WHERE proof_public_key IS NOT NULL AND {ACTIVE_SQL} LIMIT 1"
    ).fetchone()
    return row is not None


def decision_credential(
    db: sqlite3.Connection,
    approval_id: str,
    allow: bool,
    device_id: int,
    proof: DeviceProof | None,
    site_rule: SiteRule | None = None,
) -> DecidedCredentialKind | None:
    """Check, and for a proved allow consume, the credential deciding an approval.

    Call inside the BEGIN IMMEDIATE transaction that writes the
    decision. None when the approval is no longer pending, its run
    ended, or the device is revoked, still pending or gone: nothing is
    checked or consumed then. Otherwise the kind to record:
    ``device_proof`` after the proof verifies and its challenge is
    consumed, ``bearer`` for a deny (any proof sent with it is ignored,
    never consumed), for an allow from the keyless local device, or for
    an allow from a keyless paired device while no device has a key.
    An allow from a device with a key and no valid proof raises
    ``DeviceProofError``; an allow from a keyless paired device while
    any device has a key raises ``DeviceKeyRequiredError``. Neither
    consumes anything.
    """
    pending = db.execute(
        "SELECT 1 FROM approvals WHERE id=? AND status='pending'"
        " AND EXISTS (SELECT 1 FROM runs WHERE id=approvals.run_id AND status='running')",
        (approval_id,),
    ).fetchone()
    device = cast(
        "tuple[int, DeviceKind] | None",
        db.execute(
            f"SELECT proof_public_key IS NOT NULL, kind FROM devices WHERE id=? AND {ACTIVE_SQL}",
            (device_id,),
        ).fetchone(),
    )
    if pending is None or device is None:
        return None
    has_key, kind = device
    if not allow:
        return "bearer"
    # Creating a site rule loosens the policy like a category loosening
    # (task 246): it always needs a proof, bound to the exact rule in
    # the signed content, and a keyless device cannot create one at
    # all, local device included. A plain-allow signature never
    # verifies for it, so the flag cannot ride on an ordinary allow.
    if site_rule is not None and not has_key:
        raise DeviceProofError("creating a site rule needs device proof")
    if not has_key:
        if kind == "paired" and any_proof_key_registered(db):
            raise DeviceKeyRequiredError("approving needs a device with a proof key")
        return "bearer"
    if proof is None:
        raise DeviceProofError("approving needs device proof")
    new = (
        "allowed"
        if site_rule is None
        else f"allowed+site_rule:{site_rule.scheme}://{site_rule.host}"
    )
    verify_and_consume_proof(
        db, proof, f"approval:{approval_id}", "pending", new, "none", "approval_decision"
    )
    return "device_proof"
