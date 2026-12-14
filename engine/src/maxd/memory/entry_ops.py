"""The pure apply: memory operations against a parsed file, with refusals.

Every writer (chat, reflection, review) goes through :func:`apply_ops`. The
chat writer is all-or-nothing; background writers apply per op and drop the
refused ones. Refusal reasons are checked in the design's order (task 404).

Tail rules (lead decision, task 542): a move keeps its line byte-identical,
tail-less lines included, and normalizing waits for the first update that
touches the line; a merged line always gets a tail with the merge key, the
newest date among the replaced tailed lines and ``said`` when any of them is
``said`` (with no tailed line, ``said`` and ``today``); a review update keeps
the original tail date and source and changes only the text.
"""

import re
from collections.abc import Mapping
from datetime import date, datetime

from maxd.memory.entries import (
    MAX_KEY_CHARS,
    MAX_TEXT_CHARS,
    SECTIONS,
    Actor,
    Applied,
    Dropped,
    Entry,
    KeyRecord,
    Op,
    OwnerMessage,
    ParsedMemory,
    Row,
    entry_line,
    insert_into_section,
    key_hash,
    line_content,
    line_ending,
    line_hash,
    parse,
    split_lines,
)
from maxd.memory.entry_content import (
    QUOTE_CONTACT_SECTIONS,
    content_refusal,
    quote_covers,
    quote_trigger,
)

_OP_LIMITS: dict[str, int] = {"chat": 5, "reflection": 8, "review": 12}
_OPS_ALLOWED: dict[str, frozenset[str]] = {
    "chat": frozenset({"add", "update", "move", "remove"}),
    "reflection": frozenset({"add", "update"}),
    "review": frozenset({"update", "move", "merge"}),
}
_REMOVE_REASONS = frozenset({"forget", "wrong", "outdated", "duplicate"})
_KEY_SHAPE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+){0,5}")


def _bad_shape(op: Op, actor: str) -> bool:
    if op.kind not in ("add", "update", "move", "remove", "merge"):
        return True
    # A chat with no stored owner message has no evidence time: ordinary
    # ops still proceed, but no quote can lift a forget on None evidence.
    # Reflection always reads owner messages, so None there is bad shape.
    if actor == "reflection" and op.evidence_at is None:
        return True
    if op.text is not None and (not op.text or op.text != op.text.strip()):
        return True
    bases = dict(op.bases)
    if op.kind == "add":
        return not (op.section and op.key and op.text and op.source in ("said", "work"))
    if op.kind == "update":
        return not (op.key and op.text and op.source in ("said", "work") and op.key in bases)
    if op.kind == "move":
        return not (op.key and op.section and op.key in bases)
    if op.kind == "remove":
        return not (op.key and op.reason in _REMOVE_REASONS and op.key in bases)
    return not (
        2 <= len(op.keys) <= 4
        and len(set(op.keys)) == len(op.keys)
        and op.key
        and op.section
        and op.text
        and all(key in bases for key in op.keys)
    )


def _targets(op: Op) -> tuple[str, ...]:
    if op.kind in ("update", "move", "remove"):
        return (op.key,) if op.key else ()
    if op.kind == "merge":
        return op.keys
    return ()


def _new_key(op: Op) -> str | None:
    return op.key if op.kind in ("add", "merge") else None


class _Refused(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason


def quote_time(quote: str | None, owner_messages: tuple[OwnerMessage, ...]) -> datetime | None:
    """When the newest owner message carrying ``quote`` was sent, or None.

    This time, not the chat's latest message, is a quote's evidence: an
    old quote re-sent by the model after a forget lifts nothing.
    """
    if not quote:
        return None
    collapsed = " ".join(quote.split())
    if not 8 <= len(collapsed) <= 280:
        return None
    times = [sent for message, sent in owner_messages if collapsed in " ".join(message.split())]
    return max(times) if times else None


def _check_quote(
    op: Op, actor: str, section: str, owner_messages: tuple[OwnerMessage, ...]
) -> None:
    assert op.text is not None
    trigger = quote_trigger(op.text, section)
    if trigger and trigger[0] == "contact" and section not in QUOTE_CONTACT_SECTIONS:
        raise _Refused("needs_quote")
    if trigger and not op.quote:
        raise _Refused("needs_quote")
    if actor == "reflection" and not op.quote:
        raise _Refused("needs_quote")
    if not op.quote:
        return
    if quote_time(op.quote, owner_messages) is None:
        raise _Refused("quote_not_found")
    if trigger and not quote_covers(trigger[1], op.quote):
        raise _Refused("quote_not_found")


def _validate(
    op: Op,
    actor: str,
    parsed: ParsedMemory,
    key_state: Mapping[str, KeyRecord],
    today: date,
    owner_messages: tuple[OwnerMessage, ...],
    copy_keys: frozenset[str] | None,
) -> dict[str, Entry]:
    """The targeted entries by key, or raise :class:`_Refused` with the reason.

    Checks run in the design's refusal order. ``unchanged`` is raised too;
    the caller drops it without treating the batch as refused.
    """
    if op.kind not in _OPS_ALLOWED[actor]:
        raise _Refused("op_not_allowed")
    if actor == "reflection" and op.kind in ("add", "update") and op.source != "said":
        raise _Refused("op_not_allowed")
    if actor == "reflection" and op.kind == "add" and op.section == "How-to":
        raise _Refused("op_not_allowed")
    if op.section is not None and op.section not in SECTIONS:
        raise _Refused("unknown_section")
    named = [key for key in (*_targets(op), _new_key(op)) if key]
    if any(not _KEY_SHAPE.fullmatch(key) or len(key) > MAX_KEY_CHARS for key in named):
        raise _Refused("bad_key")
    by_key: dict[str, list[Entry]] = {}
    for entry in parsed.entries:
        by_key.setdefault(entry.key, []).append(entry)
    targets: dict[str, Entry] = {}
    for key in _targets(op):
        if key not in by_key:
            raise _Refused("unknown_key")
        if len(by_key[key]) > 1:
            raise _Refused("ambiguous_key")
        targets[key] = by_key[key][0]
    new_key = _new_key(op)
    if new_key and len(by_key.get(new_key, [])) > 1 and new_key not in targets:
        raise _Refused("ambiguous_key")
    if new_key and new_key in by_key and new_key not in targets:
        raise _Refused("key_exists")
    if actor == "reflection" and op.kind == "update":
        assert op.key is not None
        if targets[op.key].section == "How-to":
            raise _Refused("op_not_allowed")
    if copy_keys is not None and any(key not in copy_keys for key in targets):
        raise _Refused("not_in_your_copy")
    bases = dict(op.bases)
    if any(bases[key] != line_hash(targets[key].text) for key in targets):
        raise _Refused("stale_base")
    _check_forgotten(op, actor, key_state, owner_messages)
    _check_stale_evidence(op, key_state, owner_messages)
    if op.kind == "update":
        assert op.key is not None
        if op.text == targets[op.key].text:
            raise _Refused("unchanged")
    if op.kind == "move":
        assert op.key is not None
        if targets[op.key].section == op.section:
            raise _Refused("unchanged")
    if op.text is not None:
        section = op.section
        if section is None:
            assert op.key is not None
            section = targets[op.key].section or ""
        _check_quote(op, actor, section, owner_messages)
        if len(op.text) > MAX_TEXT_CHARS:
            raise _Refused("too_long")
        if actor == "review" and op.kind == "update":
            assert op.key is not None
            if len(op.text) > len(targets[op.key].text):
                raise _Refused("too_long")
        if op.kind == "merge" and len(op.text) > sum(len(e.text) for e in targets.values()):
            raise _Refused("too_long")
        if "\n" in op.text or "\r" in op.text:
            raise _Refused("not_one_line")
        refusal = content_refusal(op.text, section, today)
        if refusal:
            raise _Refused(refusal)
    return targets


def _check_forgotten(
    op: Op,
    actor: str,
    key_state: Mapping[str, KeyRecord],
    owner_messages: tuple[OwnerMessage, ...],
) -> None:
    # Remove and move act on an entry that is in the file now (re-added
    # after a lift, or put back by the owner): a tombstone never blocks
    # taking it out or moving it, and no quote is asked for either.
    if op.kind not in ("remove", "move") and op.key:
        record = key_state.get(key_hash(op.key))
        if record is not None and record.tombstone_kind == "forget":
            sent = quote_time(op.quote, owner_messages)
            lifted = (
                sent is not None and record.forgotten_at is not None and sent > record.forgotten_at
            )
            if not lifted:
                raise _Refused("forgotten")
    if actor == "reflection" and op.evidence_at is not None:
        newest = max(
            (
                r.forgotten_at
                for r in key_state.values()
                if r.tombstone_kind == "forget" and r.forgotten_at is not None
            ),
            default=None,
        )
        if newest is not None and op.evidence_at < newest:
            raise _Refused("forgotten")


def _check_stale_evidence(
    op: Op, key_state: Mapping[str, KeyRecord], owner_messages: tuple[OwnerMessage, ...]
) -> None:
    # The supporting message's time is the evidence: the quote's message
    # when a quote is carried, else the engine-filled evidence_at.
    evidence = quote_time(op.quote, owner_messages) or op.evidence_at
    if evidence is None:
        return
    keys = [key for key in (*_targets(op), _new_key(op)) if key]
    for key in keys:
        record = key_state.get(key_hash(key))
        if record and record.last_change_at and evidence < record.last_change_at:
            raise _Refused("stale_evidence")


def _apply_one(
    lines: list[str], op: Op, actor: str, targets: dict[str, Entry], today: date, index: int
) -> tuple[list[str], Row]:
    if op.kind == "add":
        assert op.section and op.key and op.text and op.source
        content = entry_line(op.text, op.source, today, op.key)
        row = Row(index, op.kind, op.key, op.section, None, None, op.text, op.source, None)
        return insert_into_section(lines, op.section, content), row
    if op.kind == "update":
        assert op.key and op.text and op.source
        entry = targets[op.key]
        source, day = op.source, today
        if actor == "review" and entry.source and entry.date:
            source, day = entry.source, entry.date
        lines = list(lines)
        lines[entry.line] = entry_line(op.text, source, day, entry.key) + line_ending(
            lines[entry.line]
        )
        row = Row(
            index,
            op.kind,
            entry.key,
            entry.section,
            entry.section,
            entry.text,
            op.text,
            source,
            None,
        )
        return lines, row
    if op.kind == "move":
        assert op.key and op.section
        entry = targets[op.key]
        content = line_content(lines[entry.line])
        rest = lines[: entry.line] + lines[entry.line + 1 :]
        row = Row(
            index,
            op.kind,
            entry.key,
            op.section,
            entry.section,
            entry.text,
            entry.text,
            entry.source,
            None,
        )
        return insert_into_section(rest, op.section, content), row
    if op.kind == "remove":
        assert op.key
        entry = targets[op.key]
        rest = lines[: entry.line] + lines[entry.line + 1 :]
        row = Row(
            index,
            op.kind,
            entry.key,
            entry.section,
            entry.section,
            entry.text,
            None,
            entry.source,
            op.reason,
        )
        return rest, row
    assert op.kind == "merge" and op.key and op.section and op.text
    replaced = [targets[key] for key in op.keys]
    dated = [entry for entry in replaced if entry.source and entry.date]
    if dated:
        day = max(entry.date for entry in dated if entry.date)
        source = "said" if any(entry.source == "said" for entry in dated) else "work"
    else:
        # Legacy flat lines came from memory_append, which recorded the
        # owner's own statements, so "said" is the honest default.
        day, source = today, "said"
    content = entry_line(op.text, source, day, op.key)
    gone = {entry.line for entry in replaced}
    rest = [line for index_, line in enumerate(lines) if index_ not in gone]
    sections = {entry.section for entry in replaced}
    row = Row(
        index,
        op.kind,
        op.key,
        op.section,
        sections.pop() if len(sections) == 1 else None,
        "\n".join(entry.text for entry in replaced),
        op.text,
        source,
        None,
    )
    return insert_into_section(rest, op.section, content), row


def apply_ops(
    file_text: str,
    ops: tuple[Op, ...],
    key_state: Mapping[str, KeyRecord],
    today: date,
    *,
    actor: Actor,
    owner_messages: tuple[OwnerMessage, ...] = (),
    copy_keys: frozenset[str] | None = None,
) -> Applied:
    """Apply ``ops`` to ``file_text`` purely, in the design's refusal order.

    The chat writer is all-or-nothing: the first refusal writes nothing and
    names the op and reason. Background writers (reflection, review) apply
    per op; refused ops drop and the rest land. ``unchanged`` always just
    drops. ``owner_messages`` are this chat's owner messages, for checking a
    quote is verbatim; ``copy_keys`` is the key set of the snapshot the
    writer was handed, when it was cut.
    """
    bad = [index for index, op in enumerate(ops) if _bad_shape(op, actor)]
    if actor == "chat" and bad:
        return Applied(file_text, (), (Dropped(bad[0], "bad_shape"),))
    if len(ops) > _OP_LIMITS[actor]:
        return Applied(file_text, (), (Dropped(None, "too_many_ops"),))
    lines = split_lines(file_text)
    rows: list[Row] = []
    dropped: list[Dropped] = [Dropped(index, "bad_shape") for index in bad]
    for index, op in enumerate(ops):
        if index in bad:
            continue
        parsed = parse("".join(lines))
        try:
            targets = _validate(op, actor, parsed, key_state, today, owner_messages, copy_keys)
        except _Refused as refused:
            if refused.reason == "unchanged":
                dropped.append(Dropped(index, "unchanged"))
                continue
            if actor == "chat":
                return Applied(file_text, (), (Dropped(index, refused.reason),))
            dropped.append(Dropped(index, refused.reason))
            continue
        lines, row = _apply_one(lines, op, actor, targets, today, index)
        rows.append(row)
    return Applied("".join(lines), tuple(rows), tuple(dropped))
