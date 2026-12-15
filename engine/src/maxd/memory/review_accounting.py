"""Structural fact accounting for a review pass (task 546 slice 2b).

Pure in ``(applied, ops)`` (``before_text`` is the file applied to), so
the writer's ``before_land`` seam sees exactly what would land (msg
5603). Rows replay over the before entries (same-key ops fold in row
order); the expected multiset must match: count delta = merges'
shrinkage, untargeted identical, shorten-only updates, text-identical
moves, merged-away gone, merge text/date/source rules, prose/headings
untouched bar a target heading. Names carry keys, never text. Wire
:func:`before_land_check`: it logs inside the seam, since the writer's
refused outcome (no rows) would recompute no violations.
"""

import logging
from collections import Counter
from dataclasses import astuple, dataclass
from datetime import date

from maxd.memory.entries import Applied, Entry, Op, Row, line_content, parse

_LOG = logging.getLogger(__name__)


@dataclass(slots=True)
class _Expected:
    key: str
    text: str
    section: str | None
    source: str | None
    day: date | None
    derived: bool
    any_day: bool = False  # newly tailed: today, unknown here


def _expected(entry: Entry) -> _Expected:
    return _Expected(entry.key, entry.text, entry.section, entry.source, entry.date, entry.derived)


def _one(entries: list[_Expected], key: str) -> _Expected | None:
    found = [entry for entry in entries if entry.key == key]
    return found[0] if len(found) == 1 else None


def _replay(applied: Applied, ops: tuple[Op, ...], bad: list[str]) -> list[_Expected]:
    entries = [_expected(entry) for entry in parse(applied.before_text).entries]
    seen: set[int] = set()
    merge_keys: set[str] = set()
    for row in applied.rows:
        if row.index in seen or not 0 <= row.index < len(ops):
            bad.append(f"row_index:{row.index}")
            continue
        seen.add(row.index)
        op = ops[row.index]
        if row.op != op.kind or op.kind not in ("update", "move", "merge") or row.key != op.key:
            bad.append(f"row_op_mismatch:{row.index}")
        elif op.kind == "merge":
            _merge(entries, op, row, merge_keys, bad)
        elif op.key is not None:
            _single(entries, op, row, bad)
    return entries


def _single(entries: list[_Expected], op: Op, row: Row, bad: list[str]) -> None:
    before, after = row.before, row.after
    assert op.key is not None
    entry = _one(entries, op.key)
    if entry is None:
        bad.append(f"target_missing:{op.key}")
        return
    if before != entry.text:
        bad.append(f"row_before_mismatch:{op.key}")
    if op.kind == "move":
        if after != entry.text or op.section is None:
            bad.append(f"move_text_changed:{op.key}")
        entry.section = op.section
    elif op.text is None or after != op.text:
        bad.append(f"row_after_mismatch:{op.key}")
    else:
        if len(op.text) > len(entry.text):
            bad.append(f"update_grew:{op.key}")
        entry.text = op.text
        if entry.derived:  # gains a tail: op source, today; key/section stay
            entry.source, entry.derived, entry.any_day = op.source, False, True


def _merge(entries: list[_Expected], op: Op, row: Row, seen_keys: set[str], bad: list[str]) -> None:
    before, after = row.before, row.after
    assert op.key is not None
    if seen_keys & set(op.keys):
        bad.append(f"shared_merge_key:{op.key}")
    if op.key in op.keys:
        bad.append(f"merge_key_reused:{op.key}")
    seen_keys.update(op.keys)
    targets = [_one(entries, key) for key in op.keys]
    if not 2 <= len(op.keys) <= 4 or len(set(op.keys)) != len(op.keys) or None in targets:
        bad.append(f"merge_targets:{op.key}")
        return
    found = [target for target in targets if target is not None]
    if before != "\n".join(target.text for target in found):
        bad.append(f"row_before_mismatch:{op.key}")
    if op.text is None or after != op.text or op.section is None:
        bad.append(f"row_after_mismatch:{op.key}")
        return
    if len(op.text) > sum(len(target.text) for target in found):
        bad.append(f"merge_grew:{op.key}")
    if any(entry.key == op.key and entry not in found for entry in entries):
        bad.append(f"merge_key_exists:{op.key}")
    dated = [target for target in found if target.source and (target.day or target.any_day)]
    source = "said" if not dated or any(t.source == "said" for t in dated) else "work"
    days = [target.day for target in dated if target.day is not None]
    any_day = not days or any(target.any_day for target in dated)
    merged = _Expected(
        op.key, op.text, op.section, source, None if any_day else max(days), False, any_day
    )
    entries[:] = [entry for entry in entries if entry not in found] + [merged]


def fact_accounting_violations(applied: Applied, ops: tuple[Op, ...]) -> tuple[str, ...]:
    if applied.rows and not applied.before_text:
        return ("before_missing",)
    if not applied.rows:
        return () if applied.text == applied.before_text else ("landed_without_rows",)
    bad: list[str] = []
    before, after = parse(applied.before_text).entries, parse(applied.text).entries
    applied_ops = [ops[row.index] for row in applied.rows if 0 <= row.index < len(ops)]
    merges = [op for op in applied_ops if op.kind == "merge"]
    if len(after) - len(before) != -sum(len(op.keys) - 1 for op in merges):
        bad.append("entry_count")
    targeted = {key for op in applied_ops for key in (*op.keys, *([op.key] if op.key else []))}

    def shapes(es: tuple[Entry, ...]) -> Counter[tuple[object, ...]]:
        return Counter(astuple(_expected(e))[:-1] for e in es if e.key not in targeted)

    if shapes(before) != shapes(after):
        bad.append("untargeted_changed")
    for op in merges:
        assert op.key is not None
        if sum(entry.key == op.key for entry in after) != 1:
            bad.append(f"merge_key_count:{op.key}")
        bad.extend(
            f"merged_away_present:{key}"
            for key in op.keys
            if key != op.key and any(entry.key == key for entry in after)
        )

    def prose(text: str) -> Counter[str]:
        parsed = parse(text)
        skip = {e.line for e in parsed.entries} | {line for _, line in parsed.headings}
        return Counter(c for i, line in enumerate(parsed.lines) if i not in skip
                       and (c := line_content(line)).strip())  # fmt: skip

    if prose(applied.before_text) != prose(applied.text):
        bad.append("non_entry_changed")
    heads = [Counter(n for n, _ in parse(t).headings) for t in (applied.before_text, applied.text)]
    targets = {op.section for op in applied_ops if op.kind in ("move", "merge")}
    if heads[0] - heads[1] or set(heads[1] - heads[0]) - targets:
        bad.append("headings_changed")
    remaining = Counter(astuple(_expected(entry))[:-1] for entry in after)
    for entry in _replay(applied, ops, bad):
        shape = astuple(entry)[:-1]
        match = (
            shape
            if not entry.any_day and remaining[shape]
            else next(
                (
                    s
                    for s in remaining
                    if entry.any_day and remaining[s] and s[:4] == shape[:4] and s[4] and not s[5]
                ),
                None,
            )
        )
        if match is None:
            bad.append(f"result_mismatch:{entry.key}")
        else:
            remaining[match] -= 1
    if any(remaining.values()):
        bad.append("result_extra_entries")
    return tuple(dict.fromkeys(bad))


def check_fact_accounting(applied: Applied, ops: tuple[Op, ...]) -> bool:
    return not fact_accounting_violations(applied, ops)


def before_land_check(applied: Applied, ops: tuple[Op, ...]) -> bool:
    if check_fact_accounting(applied, ops):
        return True
    log_fact_accounting_refusal(applied, ops)
    return False


def log_fact_accounting_refusal(applied: Applied, ops: tuple[Op, ...]) -> None:
    keys = [key for op in ops for key in (op.keys or ((op.key,) if op.key else ()))]
    extra = dict(violations=list(fact_accounting_violations(applied, ops)),
                 applied_rows=len(applied.rows), dropped=len(applied.dropped),
                 op_kinds=[op.kind for op in ops], op_keys=keys)  # fmt: skip
    _LOG.warning("memory_review_fact_accounting_refused", extra=extra)
