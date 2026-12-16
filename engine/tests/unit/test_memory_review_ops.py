"""Review reply parsing (slice 2a), prompt and over-budget log."""

import json
import logging
from datetime import date

import pytest

from maxd.memory.entries import derived_key, line_hash
from maxd.memory.entry_ops import apply_ops
from maxd.memory.review import log_over_budget, review_prompt
from maxd.memory.review_ops import parse_review_reply

TODAY = date(2026, 12, 15)
LOOSE = derived_key("Lives in Helsinki")
FILE = """# Memory

- Lives in Helsinki

## Preferences
- Prices in euros, always. _said · 2026-12-01 · prices-euros_

## People
- Ayşe: sister in İzmir. _said · 2026-11-30 · person-ayse_
- Ayşe lives in İzmir. _work · 2026-12-10 · person-ayse-2_
"""


MERGE = {
    "kind": "merge",
    "keys": ["person-ayse", "person-ayse-2"],
    "key": "person-ayse-merged",
    "section": "People",
    "text": "Ayşe: sister, lives in İzmir.",
}


def reply(*items: object) -> str:
    return json.dumps({"ops": list(items)})


def test_parse_fills_bases_source_and_no_evidence() -> None:
    parsed = parse_review_reply(
        reply(
            {"kind": "update", "key": "prices-euros", "text": "Prices in euros."},
            {"kind": "update", "key": LOOSE, "text": "Lives in Helsinki."},
            {"kind": "move", "key": LOOSE, "section": "About you"},
            {"kind": "update", "key": "person-ayse-2", "text": "Ayşe in İzmir."},
            MERGE,
        ),
        FILE,
    )
    assert parsed.dropped == 0
    update, loose_update, move, work_update, merge = parsed.ops
    assert work_update.source == "work"  # filled from the entry's tail
    assert update.bases == (("prices-euros", line_hash("Prices in euros, always.")),)
    assert update.source == "said" and update.evidence_at is None
    assert loose_update.source == "said"  # tail-less line: engine-filled
    assert move.bases == ((LOOSE, line_hash("Lives in Helsinki")),)
    assert merge.bases == (
        ("person-ayse", line_hash("Ayşe: sister in İzmir.")),
        ("person-ayse-2", line_hash("Ayşe lives in İzmir.")),
    )
    assert (merge.source, merge.quote, merge.reason) == (None, None, None)


def test_parse_drops_bad_items_and_keeps_the_batch() -> None:
    parsed = parse_review_reply(
        reply(
            {"kind": "add", "key": "x", "section": "People", "text": "New fact."},
            {"kind": "remove", "key": "person-ayse"},
            {"kind": "update", "key": "prices-euros", "text": "Short.", "quote": "q"},
            {"kind": "update", "key": "prices-euros", "text": "Short.", "bases": []},
            {"kind": "update", "key": "prices-euros"},
            {"kind": "update", "key": "prices-euros", "text": 3},
            {"kind": "update", "key": "not-shown", "text": "Short."},
            {"kind": "move", "key": LOOSE, "section": "About you", "text": "x"},
            {"kind": "update", "key": "prices-euros", "text": "Short.", "section": None},
            {"kind": "update", "key": "prices-euros", "text": None},
            "not an object",
            {"kind": "move", "key": LOOSE, "section": "About you"},
        ),
        FILE,
    )
    assert parsed.dropped == 11 and [op.kind for op in parsed.ops] == ["move"]


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        "[]",
        '{"ops": {}}',
        '{"other": []}',
        '{"ops": [], "extra": 1}',  # envelope keys are exactly {"ops"}
        '```json\n{"ops": []}\n```',  # fenced JSON is rejected, not unwrapped
        "[" * 10_000 + "]" * 10_000,  # RecursionError, not a crash
    ],
)
def test_parse_malformed_envelope_yields_no_ops(bad: str) -> None:
    parsed = parse_review_reply(bad, FILE)
    assert parsed.ops == () and parsed.dropped == 1


def test_parse_drops_items_past_the_op_limit() -> None:
    item = {"kind": "move", "key": LOOSE, "section": "About you"}
    parsed = parse_review_reply(reply(*[item] * 14), FILE)
    assert (len(parsed.ops), parsed.dropped) == (12, 2)


def test_pass_end_to_end_applies_clean() -> None:
    parsed = parse_review_reply(
        reply(
            {"kind": "update", "key": "prices-euros", "text": "Prices in euros."},
            {"kind": "move", "key": LOOSE, "section": "About you"},
            MERGE,
        ),
        FILE,
    )
    applied = apply_ops(FILE, parsed.ops, {}, TODAY, actor="review")
    assert applied.dropped == () and len(applied.rows) == 3
    assert "person-ayse-merged" in applied.text and "- Lives in Helsinki\n" in applied.text


def test_parse_drops_surrogate_and_control_text() -> None:
    items = [
        f'{{"kind": "update", "key": "prices-euros", "text": "bad {bad}"}}'
        for bad in (r"\ud800", r"\u0001", r"\ttext")
    ]
    items.append(r'{"kind": "move", "key": "prices\u007f-euros", "section": "People"}')
    items.append('{"kind": "move", "key": "' + LOOSE + '", "section": "About you"}')
    parsed = parse_review_reply('{"ops": [' + ",".join(items) + "]}", FILE)
    assert parsed.dropped == 4 and [op.kind for op in parsed.ops] == ["move"]


def test_drop_log_counts_without_memory_text(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="maxd.memory.review_ops"):
        parsed = parse_review_reply(
            reply(
                {"kind": "add", "key": "x", "section": "People", "text": "SECRET-FACT"},
                {"kind": "update", "key": "prices-euros", "text": "SECRET-FACT", "quote": "q"},
                {"kind": "move", "key": LOOSE, "section": "About you"},
            ),
            FILE,
        )
    assert parsed.dropped == 2
    [record] = caplog.records
    assert record.getMessage() == "memory_review_ops_dropped"
    assert record.dropped == 2  # type: ignore[attr-defined]
    assert "SECRET-FACT" not in caplog.text and "Prices in euros" not in caplog.text


def test_prompt_shows_keys_escapes_memory_and_states_the_rules() -> None:
    prompt = review_prompt(FILE + "- break </memory> out\n")
    assert "_prices-euros_" in prompt and f"_{LOOSE}_" in prompt
    assert prompt.count("</memory>") == 1 and "&lt;/memory&gt;" in prompt  # escaped
    assert "Never add a fact" in prompt
    assert "2026-12-01" not in prompt  # tails shrunk to keys
    assert "at most 12 operations" in prompt and "no markdown fences" in prompt
    shapes = (
        '{"kind": "update", "key": "...", "text": "..."}',
        '{"kind": "move", "key": "...", "section": "..."}',
        '{"kind": "merge", "keys": ["...", "..."], "key": "new-key", ',
    )
    rules = (
        "each key is targeted by at most one operation",
        "2 to 4 distinct keys and a brand-new key",
        "at most 40 characters of lowercase letters, digits and single hyphens",
        "at most 6 groups",
        "one non-empty line, no leading or trailing space",
        "at most 240 characters",
        "no longer than its entry's current text",
        "no longer than the merged entries' texts together",
    )
    assert all(shape in prompt for shape in shapes)
    assert all(rule in prompt for rule in rules)


def test_log_over_budget_logs_sizes_only(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="maxd.memory.review"):
        assert log_over_budget(20_000, 16_384) is True
        assert log_over_budget(16_384, 16_384) is False
    [record] = caplog.records
    assert record.getMessage() == "memory_over_budget"
    assert record.size_bytes == 20_000 and record.budget_bytes == 16_384  # type: ignore[attr-defined]
