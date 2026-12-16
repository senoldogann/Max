"""Parse a review reply into ops (slice 2a; accounting is slice 2b).

The model answers with one JSON object, ``{"ops": [...]}``, naming only
``update``/``move``/``merge`` ops (task 546 design §5). Each item is
validated on its own against a strict shape; an invalid item drops with
a logged count and never fails the batch. ``bases`` and the update
``source`` are engine-filled from the snapshot the model was shown,
``evidence_at`` stays ``None`` (a review carries no owner evidence, so
it can never lift a forget), and items past the review op limit drop
here so ``apply_ops`` never sees a batch it would refuse whole. What
survives still goes through ``apply_ops(actor="review")``, which owns
every semantic rule; this module adds no second checker. Fenced JSON
is rejected, not unwrapped (the prompt asks for bare JSON), and lone
surrogates/control characters in any string field drop the item.
"""

import json
import logging
from dataclasses import dataclass
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, ValidationError

from maxd.memory.entries import Entry, Op, line_hash, parse

_LOG = logging.getLogger(__name__)

#: Most ops one review pass may land; mirrors the review limit in
#: ``entry_ops`` so extras drop per item instead of refusing the batch.
MAX_REVIEW_OPS = 12

#: Fields each op kind may carry; anything else present drops the item.
_FIELDS: dict[str, frozenset[str]] = {
    "update": frozenset({"kind", "key", "text"}),
    "move": frozenset({"kind", "key", "section"}),
    "merge": frozenset({"kind", "keys", "key", "section", "text"}),
}


class _Item(BaseModel):
    """One reply item; unknown fields (quote, bases, ...) refuse it."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["update", "move", "merge"]
    key: str | None = None
    keys: list[str] | None = None
    section: str | None = None
    text: str | None = None


@dataclass(frozen=True, slots=True)
class ParsedReview:
    """The ops that survived parsing, and how many items dropped."""

    ops: tuple[Op, ...]
    dropped: int


def _snapshot_entries(snapshot: str) -> dict[str, Entry]:
    """Snapshot entries by key, keeping only keys that name one line."""
    by_key: dict[str, list[Entry]] = {}
    for entry in parse(snapshot).entries:
        by_key.setdefault(entry.key, []).append(entry)
    return {key: found[0] for key, found in by_key.items() if len(found) == 1}


def _bad_text(value: str) -> bool:
    """A lone surrogate or control character, which no entry may carry."""
    return any(
        ord(char) < 0x20 or ord(char) == 0x7F or 0xD800 <= ord(char) <= 0xDFFF for char in value
    )


def _to_op(item: _Item, entries: dict[str, Entry]) -> Op | None:
    """One validated item as an engine-filled op, or None to drop it.

    Exactly the kind's fields must be present (``model_fields_set``, so
    an extra field set to ``null`` still drops) and none may be null.
    """
    if item.model_fields_set != set(_FIELDS[item.kind]):
        return None
    needed = [getattr(item, name) for name in _FIELDS[item.kind] - {"kind"}]
    strings = [item.key, item.section, item.text, *(item.keys or ())]
    if any(value is None for value in needed):
        return None
    if any(value is not None and _bad_text(value) for value in strings):
        return None
    targets = tuple(item.keys or ()) if item.kind == "merge" else (item.key or "",)
    if any(key not in entries for key in targets):
        return None  # a key the model was not shown (or an ambiguous one)
    if item.kind == "merge" and item.key in entries:
        return None  # merge key must be brand-new, not a shown/merged key
    bases = tuple((key, line_hash(entries[key].text)) for key in targets)
    source = None
    if item.kind == "update":
        assert item.key is not None
        source = entries[item.key].source or "said"  # tail-less lines: said
    return Op(
        kind=item.kind,
        section=item.section,
        key=item.key,
        keys=tuple(item.keys or ()),
        text=item.text,
        source=source,
        bases=bases,
        evidence_at=None,
    )


def parse_review_reply(reply: str, snapshot: str) -> ParsedReview:
    """Parse ``reply`` against the ``snapshot`` the model was shown.

    A malformed envelope (not a JSON object with exactly an ``ops``
    list; fenced JSON and extra envelope keys included) drops as one
    item and yields no ops. Only the first ``MAX_REVIEW_OPS`` items
    are considered; the rest drop. Drops log a count, no text.
    """
    try:
        envelope: object = json.loads(reply)
    except (ValueError, RecursionError):
        envelope = None
    raw_ops = None
    if isinstance(envelope, dict) and set(cast("dict[str, object]", envelope)) == {"ops"}:
        raw_ops = cast("dict[str, object]", envelope)["ops"]
    if not isinstance(raw_ops, list):
        _LOG.warning("memory_review_ops_dropped", extra={"dropped": 1})
        return ParsedReview((), 1)
    items = cast("list[object]", raw_ops)
    entries = _snapshot_entries(snapshot)
    ops: list[Op] = []
    dropped = max(0, len(items) - MAX_REVIEW_OPS)
    for raw in items[:MAX_REVIEW_OPS]:
        try:
            item = _Item.model_validate(raw)
        except (ValidationError, RecursionError):
            dropped += 1
            continue
        op = _to_op(item, entries)
        if op is None:
            dropped += 1
        else:
            ops.append(op)
    if dropped:
        _LOG.warning("memory_review_ops_dropped", extra={"dropped": dropped})
    return ParsedReview(tuple(ops), dropped)


__all__ = ["MAX_REVIEW_OPS", "ParsedReview", "parse_review_reply"]
