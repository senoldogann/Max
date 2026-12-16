"""The pure checker for reflection-proposed memory ops (task 544).

A proposal is add/update only, with a verbatim owner quote and a why.
This module pre-validates what the keyed apply cannot see — the why, the
quote being verbatim in the *selected* input (a quote from a dropped
pasted paragraph never validates), duplicate keys in the batch,
forget-shaped text, and anything a shadow row would store leaking a
secret, PII, a contact value, a ``<memory>`` tag or invisible
characters through the key, why or quote — then delegates everything
else to :func:`maxd.memory.entry_ops.apply_ops` with
``actor="reflection"``: key rules (``bad_key``, ``key_exists``,
``ambiguous_key``), the How-to ban, forgotten tombstones, stale
evidence, and the content refusals that reject secret, injection and
forget stores. Acceptance here is a dry run; the writer re-validates
under the write lock, and shadow promotion must re-validate too.

The checker takes the selected input as plain ``owner_messages`` (the
``(text, created_at)`` pairs selection produces), not the selection
type, so it stands alone from input selection.
"""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from maxd.memory.entries import Dropped, KeyRecord, Op, OwnerMessage, line_hash, parse
from maxd.memory.entry_content import content_refusal, fold, quote_trigger
from maxd.memory.entry_ops import apply_ops
from maxd.memory.evidence import quote_time

MAX_WHY_CHARS = 280
#: The reflection batch cap, mirroring entry_ops' per-actor limit. It
#: applies to the whole proposed batch: over it, nothing applies, even
#: ops that would have failed precheck on their own.
MAX_OPS = 8

_FORGET_SHAPED = re.compile(
    r"^\s*(?:please\s+)?(?:forget(?!-me-not)|delete|remove|erase|unut|sil)\b"
    r"|^\s*lütfen\b.*\b(?:unut|sil)(?:un|unuz)?\b"
    r"|\b(?:unut|sil)(?:un|unuz)?\s*[.!]?\s*$"
    r"|\b(?:wants?|asked|asking)\s+(?:max\s+|you\s+|me\s+)?to\s+"
    r"(?:forget|delete|remove|erase)\b"
    r"|\bwants?\b[^.]*\bforgotten\b"
    r"|\bmax\s+(?:should|must|needs\s+to)\s+(?:forget|delete|remove|erase)\b"
    r"|\b(?:unutmasını|silinmesini|unutulmasını)\s+istiyor\b"
)
_TAG_LIKE = re.compile(r"[<\uff1c\uff64\u2329\u3008\u27e8]\s*/?\s*(?:soul|memory)\b")


@dataclass(frozen=True, slots=True)
class ReflectionOp:
    """One proposed op as the reflection prompt emits it (slice 3)."""

    kind: str
    section: str | None
    key: str | None
    text: str | None
    quote: str | None
    why: str | None


@dataclass(frozen=True, slots=True)
class AcceptedOp:
    """One op that may land, with its why kept beside it, not in ``reason``."""

    op: Op
    why: str


@dataclass(frozen=True, slots=True)
class CheckedOps:
    """Accepted ops and per-op drops, indices naming the proposed batch."""

    accepted: tuple[AcceptedOp, ...]
    dropped: tuple[Dropped, ...]


def _shadow_refusal(text: str, section: str, today: date, *, contact: bool) -> str | None:
    """What must never reach a shadow row through ``text``, if anything.

    A shadow row stores the proposed key, why and quote, so each gets
    the never-stored check even when the entry text is clean: secrets
    and PII (``secret:*`` / ``pii:*``), ``<memory>``/``<soul>`` tags and
    invisible characters. With ``contact``, an email or phone number
    refuses too (``pii:contact``) — the why and key have no business
    carrying one; a quote may, when the entry itself keeps the contact
    under the quote rules. Checked independently of
    ``content_refusal``'s first-refusal order, so a milder refusal
    (a URL, a task date) cannot mask a tag or invisible character.
    Whitespace is not invisible here: a quote may span lines.
    """
    refusal = content_refusal(text, section, today)
    if refusal and refusal.startswith(("secret:", "pii:")):
        return refusal
    if contact:
        trigger = quote_trigger(text, section)
        if trigger and trigger[0] == "contact":
            return "pii:contact"
    if _TAG_LIKE.search(fold(unicodedata.normalize("NFKC", text))):
        return "tag_like"
    if any(
        unicodedata.category(char) in ("Cf", "Cc", "Zl", "Zp")
        for char in text
        if not char.isspace()
    ):
        return "invisible_char"
    return None


def _precheck(
    proposed: ReflectionOp, owner_messages: tuple[OwnerMessage, ...], today: date
) -> str | None:
    """The first refusal apply_ops cannot see, or None to delegate."""
    if proposed.kind not in ("add", "update"):
        return "op_not_allowed"
    # An update naming How-to is a move into the banned section in
    # disguise; any other section on an update is normalized away at
    # conversion (the target entry's section governs).
    if proposed.kind == "update" and fold(proposed.section or "") == "how-to":
        return "op_not_allowed"
    why = (proposed.why or "").strip()
    if not why:
        return "missing_why"
    if len(why) > MAX_WHY_CHARS:
        return "why_too_long"
    # Preferences exempts addressed phrases: a why may quote one.
    refusal = content_refusal(why, "Preferences", today)
    if refusal:
        return refusal
    refusal = _shadow_refusal(why, "Preferences", today, contact=True)
    if refusal:
        return refusal
    if not proposed.quote:
        return "needs_quote"
    if quote_time(proposed.quote, owner_messages) is None:
        return "quote_not_found"
    refusal = _shadow_refusal(
        proposed.quote, proposed.section or "Preferences", today, contact=False
    )
    if refusal:
        return refusal
    if proposed.key:
        refusal = _shadow_refusal(proposed.key, "Preferences", today, contact=True)
        if refusal:
            return refusal
    if proposed.text and _FORGET_SHAPED.search(fold(proposed.text)):
        return "forget_shaped"
    return None


def check_ops(
    proposed: tuple[ReflectionOp, ...],
    *,
    file_text: str,
    key_state: Mapping[str, KeyRecord],
    today: date,
    owner_messages: tuple[OwnerMessage, ...],
    copy_keys: frozenset[str] | None,
) -> CheckedOps:
    """Validate proposed reflection ops against the snapshot and input.

    ``copy_keys`` is required (pass None only when the prompt copy was
    not cut): forgetting it would silently let an update target a key
    outside the copy the model was handed.
    """
    if len(proposed) > MAX_OPS:
        return CheckedOps((), (Dropped(None, "too_many_ops"),))
    dropped: list[Dropped] = []
    kept: list[tuple[int, ReflectionOp]] = []
    seen_keys: set[str] = set()
    for index, op in enumerate(proposed):
        refusal = _precheck(op, owner_messages, today)
        # Only an op that passes precheck consumes its key: a dropped
        # first proposal must not make a valid second one a duplicate.
        if refusal is None and op.key is not None:
            if op.key in seen_keys:
                refusal = "duplicate_key"
            else:
                seen_keys.add(op.key)
        if refusal:
            dropped.append(Dropped(index, refusal))
        else:
            kept.append((index, op))
    entries = {entry.key: entry for entry in parse(file_text).entries}
    converted: list[Op] = []
    for _, op in kept:
        target = entries.get(op.key) if op.kind == "update" and op.key else None
        converted.append(
            Op(
                kind=op.kind,  # type: ignore[arg-type]
                # Update section is normalized away; add keeps its own.
                section=op.section if op.kind == "add" else None,
                key=op.key,
                text=op.text,
                source="said",
                quote=op.quote,
                # A missing target still carries a base, so apply_ops
                # reaches its unknown_key refusal instead of bad_shape.
                bases=((op.key, line_hash(target.text if target else "")),)
                if op.kind == "update" and op.key
                else (),
                evidence_at=quote_time(op.quote, owner_messages),
            )
        )
    applied = apply_ops(
        file_text,
        tuple(converted),
        key_state,
        today,
        actor="reflection",
        owner_messages=owner_messages,
        copy_keys=copy_keys,
    )
    refused = {drop.index: drop.reason for drop in applied.dropped}
    if None in refused:
        return CheckedOps((), (Dropped(None, refused[None]),))
    accepted: list[AcceptedOp] = []
    for position, (index, op) in enumerate(kept):
        if position in refused:
            dropped.append(Dropped(index, refused[position]))
        else:
            assert op.why is not None
            accepted.append(AcceptedOp(converted[position], op.why.strip()))
    dropped.sort(key=lambda drop: drop.index if drop.index is not None else -1)
    return CheckedOps(tuple(accepted), tuple(dropped))
