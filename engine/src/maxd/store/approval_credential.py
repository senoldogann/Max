"""Which credential may decide one pending approval (tasks 215, 279, 717).

``docs/device-proof.md`` section 4: an allow from any active paired
device or the local device is decided by bearer (task 717); a proof
sent with it is ignored, never consumed. A deny tightens and never
needs proof. Creating a site rule still loosens the policy and needs
its own proof bound to the exact rule (task 246).
"""

import sqlite3

from maxd.approvals.types import DecidedCredentialKind
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof
from maxd.store.device_status import ACTIVE_SQL
from maxd.store.site_rules import SiteRule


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
    """Check, and for a proved site rule consume, the credential deciding an approval.

    Call inside the BEGIN IMMEDIATE transaction that writes the
    decision. None when the approval is no longer pending, its run
    ended, or the device is revoked, still pending or gone: nothing is
    checked or consumed then. Otherwise the kind to record: ``bearer``
    for every plain allow or deny (any proof sent with it is ignored,
    never consumed), or ``device_proof`` after a site-rule proof
    verifies and its challenge is consumed. Creating a site rule from
    a device without a key raises ``DeviceProofError``.
    """
    pending = db.execute(
        "SELECT 1 FROM approvals WHERE id=? AND status='pending'"
        " AND EXISTS (SELECT 1 FROM runs WHERE id=approvals.run_id AND status='running')",
        (approval_id,),
    ).fetchone()
    has_key = db.execute(
        f"SELECT proof_public_key IS NOT NULL FROM devices WHERE id=? AND {ACTIVE_SQL}",
        (device_id,),
    ).fetchone()
    if pending is None or has_key is None:
        return None
    # Approvals are bearer-only (task 717): a proof sent with an allow is
    # ignored, never consumed.
    if not allow or site_rule is None:
        return "bearer"
    # Creating a site rule loosens the policy like a category loosening
    # (task 246): it always needs a proof, bound to the exact rule in
    # the signed content, and a keyless device cannot create one at
    # all, local device included. A plain-allow signature never
    # verifies for it, so the flag cannot ride on an ordinary allow.
    if not has_key[0]:
        raise DeviceProofError("creating a site rule needs device proof")
    if proof is None:
        raise DeviceProofError("creating a site rule needs device proof")
    new = f"allowed+site_rule:{site_rule.scheme}://{site_rule.host}"
    verify_and_consume_proof(
        db, proof, f"approval:{approval_id}", "pending", new, "none", "approval_decision"
    )
    return "device_proof"
