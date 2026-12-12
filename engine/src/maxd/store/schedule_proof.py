"""Which schedule patches need a device proof, and proving them.

``docs/device-proof.md`` section 4: switching Ask Risky to Full Auto
needs a ``schedule_mode`` proof and carries no other change, and a
content edit to a schedule that is or becomes Full Auto needs a
``schedule_edit`` proof over the merged spec, so the proof bound at
creation cannot be bypassed by editing what runs (task 278).
Disabling, lowering to Ask Risky and every Ask Risky edit need no
proof, and a proof attached to such a change is ignored, never
consumed.
"""

import sqlite3

from maxd.schedules.models import (
    ScheduleOut,
    SchedulePatch,
    ScheduleSpec,
    schedule_edit_proof_target,
)
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof

#: The fields a Full Auto edit proof binds: what runs and when. The
#: approval mode is judged separately, and the rest (goal, provider,
#: desktop, enabled) never needs proof on its own.
CONTENT_FIELDS = ("prompt", "kind", "cron", "run_at", "timezone")


def merged_spec(prior: ScheduleOut, patch: SchedulePatch) -> ScheduleSpec:
    """The spec one patch would store, merged over the stored row."""
    before = prior.model_dump(include=set(ScheduleSpec.model_fields))
    return ScheduleSpec.model_validate(
        before | patch.model_dump(exclude_unset=True, exclude={"proof"})
    )


def prove_patch(
    db: sqlite3.Connection,
    schedule_id: str,
    prior: ScheduleOut,
    patch: SchedulePatch,
    proof: DeviceProof | None,
) -> ScheduleSpec:
    """Verify the proof one patch needs, if any; return its merged spec.

    The caller holds ``BEGIN IMMEDIATE``, so the check, the challenge
    consumption and the write share one transaction and any failure
    writes nothing. A loosening that carries more than the mode (and,
    for an edit, the content) raises ``ValueError``.
    """
    spec = merged_spec(prior, patch)
    content_changed = any(getattr(spec, field) != getattr(prior, field) for field in CONTENT_FIELDS)
    loosening = prior.approval_mode == "ask_risky" and spec.approval_mode == "full_auto"
    if loosening and not content_changed:
        if patch.model_fields_set - {"approval_mode", "proof"}:
            raise ValueError("a loosening changes only the approval mode")
        if proof is None:
            raise DeviceProofError("loosening needs device proof")
        verify_and_consume_proof(
            db,
            proof,
            f"schedule:{schedule_id}",
            prior.approval_mode,
            spec.approval_mode,
            "none",
            "schedule_mode",
        )
    elif spec.approval_mode == "full_auto" and content_changed:
        # A loosening that also edits content signs the new spec
        # instead of the bare mode switch; it still carries nothing
        # beyond the edit and the mode.
        if loosening and patch.model_fields_set - {"approval_mode", "proof", *CONTENT_FIELDS}:
            raise ValueError("a loosening changes only the approval mode")
        if proof is None:
            raise DeviceProofError("editing a full_auto schedule needs device proof")
        verify_and_consume_proof(
            db,
            proof,
            schedule_edit_proof_target(schedule_id, spec),
            prior.approval_mode,
            spec.approval_mode,
            "none",
            "schedule_edit",
        )
    return spec
