"""Record one shadow reflection pass as proposed rows (task 544).

The wiring hands this module the checker's verdict and the exact
MEMORY.md snapshot the ops were checked against. Each accepted op
becomes one proposed row — an add carries its own section, an update
carries the target entry's section and text from the snapshot, the
same shape ``entry_ops`` rows use — and the snapshot's SHA-256 pins
both file hashes, so a later promotion re-validates against the file
the pass actually judged. Nothing here writes the memory file: in
shadow mode the proposed rows and the capture count are the whole
effect, and an empty pass still records its capture row.

The checker only accepts add/update ops with a key, text and (for an
add) a section, so anything else reaching this module is a wiring
bug. It raises ``ValueError`` and records nothing rather than
silently dropping the op: a shadow pass that loses accepted ops
would understate the capture rate the shadow period exists to
measure. ``proposed_count`` is validated by the store, which refuses
a count below the accepted rows.
"""

import hashlib
from datetime import datetime

from maxd.memory.entries import Entry, parse
from maxd.memory.reflection_ops import AcceptedOp, CheckedOps
from maxd.store.memory_proposed import MemoryProposedStore, ProposedRow


def record_shadow_pass(
    store: MemoryProposedStore,
    conversation_id: str,
    batch_id: str,
    checked: CheckedOps,
    *,
    proposed_count: int,
    file_text: str,
    now: datetime,
) -> None:
    """Store one checked pass: proposed rows plus its capture count."""
    entries: dict[str, Entry] = {}
    duplicated: set[str] = set()
    for entry in parse(file_text).entries:
        if entry.key in entries:
            duplicated.add(entry.key)
        entries[entry.key] = entry
    rows = tuple(_proposed_row(accepted, entries, duplicated) for accepted in checked.accepted)
    file_sha256 = hashlib.sha256(file_text.encode("utf-8")).hexdigest()
    store.record_shadow(conversation_id, batch_id, rows, proposed_count, file_sha256, now)


def _proposed_row(
    accepted: AcceptedOp, entries: dict[str, Entry], duplicated: set[str]
) -> ProposedRow:
    op = accepted.op
    if op.kind not in ("add", "update"):
        raise ValueError(f"shadow recorder cannot record a {op.kind!r} op")
    if not op.key or not op.text:
        raise ValueError(f"accepted {op.kind} op is missing its key or text")
    if not accepted.why.strip():
        raise ValueError(f"accepted {op.kind} op for {op.key!r} is missing its why")
    if op.kind == "add":
        if not op.section:
            raise ValueError(f"accepted add op for {op.key!r} is missing its section")
        section, section_before, before = op.section, None, None
    else:
        if op.key in duplicated:
            raise ValueError(f"update target {op.key!r} is duplicated in the snapshot")
        target = entries.get(op.key)
        if target is None:
            raise ValueError(f"update target {op.key!r} is absent from the snapshot")
        section = section_before = target.section
        before = target.text
    return ProposedRow(
        op=op.kind,
        key=op.key,
        section=section,
        section_before=section_before,
        before=before,
        after=op.text,
        source=op.source,
        quote=op.quote,
        why=accepted.why,
        evidence_at=op.evidence_at,
    )
