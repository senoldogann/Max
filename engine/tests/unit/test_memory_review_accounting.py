"""Fact accounting (slice 2b): clean review results pass, tampered fail."""

import json
import logging
from dataclasses import replace
from datetime import date

import pytest

from maxd.memory.entries import Applied, Op, Row, derived_key
from maxd.memory.entry_ops import apply_ops
from maxd.memory.review_accounting import before_land_check
from maxd.memory.review_accounting import check_fact_accounting as check
from maxd.memory.review_accounting import fact_accounting_violations as violations_of
from maxd.memory.review_ops import parse_review_reply

LOOSE = derived_key("Lives in Helsinki")
FILE = """# Memory
Owner prose stays.
- Lives in Helsinki
## Preferences
- Prices in euros, always. _said · 2026-12-01 · prices-euros_
## People
- Ayşe: sister in İzmir. _said · 2026-11-30 · person-ayse_
- Ayşe lives in İzmir. _work · 2026-12-10 · person-ayse-2_
## Routines
- Sauna on Fridays. _work · 2026-11-01 · sauna-friday_
"""
# fmt: off
ITEMS = [
    {"kind": "update", "key": "prices-euros", "text": "Prices in euros."},
    {"kind": "move", "key": LOOSE, "section": "About you"},
    {"kind": "update", "key": LOOSE, "text": "In Helsinki."},
    {"kind": "merge", "keys": ["person-ayse", "person-ayse-2"], "key": "person-ayse-merged",
     "section": "People", "text": "Ayşe: sister, lives in İzmir."},
]
# fmt: on


def clean() -> tuple[Applied, tuple[Op, ...]]:
    ops = parse_review_reply(json.dumps({"ops": ITEMS}), FILE).ops
    applied = apply_ops(FILE, ops, {}, date(2026, 12, 15), actor="review")
    assert applied.dropped == () and len(applied.rows) == 4
    return applied, ops


def test_clean_result_folds_same_key_ops_and_passes() -> None:
    applied, ops = clean()  # move then update the loose line, merge, shorten
    assert applied.before_text == FILE and violations_of(applied, ops) == ()
    assert check(applied, ops) is True
    assert "_said · 2026-12-10 · person-ayse-merged_" in applied.text  # newest, said wins


@pytest.mark.parametrize(
    ("old", "new", "violation"),
    [
        ("Sauna on Fridays.", "Sauna on Mondays.", "untargeted_changed"),
        ("- Sauna on Fridays. _work · 2026-11-01 · sauna-friday_\n", "", "entry_count"),
        ("Prices in euros.", "Prices in euros, always, everywhere.", "result_mismatch"),
        ("In Helsinki.", "In Espoo.", "result_mismatch"),
        ("person-ayse-merged", "person-ayse", "merged_away_present"),
        ("Ayşe: sister, lives in İzmir.", "Ayşe: sister.", "result_mismatch"),
        (
            "_said · 2026-12-01 · prices-euros_",
            "_work · 2026-12-01 · prices-euros_",
            "result_mismatch",
        ),
        (
            "_said · 2026-12-01 · prices-euros_",
            "_said · 2026-12-02 · prices-euros_",
            "result_mismatch",
        ),
        ("Owner prose stays.", "Owner prose changed.", "non_entry_changed"),
    ],
)
def test_tampered_result_is_caught(old: str, new: str, violation: str) -> None:
    applied, ops = clean()
    tampered = replace(applied, text=applied.text.replace(old, new, 1))
    violations = violations_of(tampered, ops)
    assert any(name.startswith(violation) for name in violations), violations
    assert check(tampered, ops) is False


def test_added_entry_and_duplicate_merge_key_are_caught() -> None:
    applied, ops = clean()
    added = replace(applied, text=applied.text + "- New fact. _said · 2026-12-15 · new-fact_\n")
    assert "entry_count" in violations_of(added, ops)
    line = next(line for line in applied.text.splitlines() if "person-ayse-merged" in line)
    doubled = replace(applied, text=applied.text + line + "\n")
    assert "merge_key_count:person-ayse-merged" in violations_of(doubled, ops)
    headed = replace(applied, text=applied.text + "## Lessons\n")
    assert "headings_changed" in violations_of(headed, ops)
    reuse = dict(kind="merge", keys=["person-ayse", "person-ayse-2"], key="person-ayse",
                 section="People", text="Ayşe: sister, lives in İzmir.")  # fmt: skip
    assert parse_review_reply(json.dumps({"ops": [reuse]}), FILE).dropped == 1


def test_shared_merge_key_add_row_and_missing_before_are_violations() -> None:
    applied, ops = clean()
    shared = Op("merge", "People", "shared", ("person-ayse", "prices-euros"), "x")
    row = Row(len(ops), "merge", "shared", "People", None, "a\nb", "x", "said", None)
    violations = violations_of(replace(applied, rows=(*applied.rows, row)), (*ops, shared))
    assert "shared_merge_key:shared" in violations
    add = Op("add", "People", "new", (), "New.", "said")
    add_row = Row(0, "add", "new", "People", None, None, "New.", "said", None)
    assert violations_of(Applied(FILE, (add_row,), (), FILE), (add,))
    assert violations_of(replace(applied, before_text=""), ops) == ("before_missing",)
    assert violations_of(Applied(FILE, (), (), FILE), ()) == ()
    assert violations_of(Applied(FILE + "x", (), (), FILE), ()) != ()


def test_refusal_log_fields_no_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    applied, ops = clean()
    tampered = replace(applied, text=applied.text.replace("Sauna on Fridays.", "SECRET-FACT"))
    with caplog.at_level(logging.WARNING, logger="maxd.memory.review_accounting"):
        assert before_land_check(tampered, ops) is False  # logs inside the seam
        assert before_land_check(applied, ops) is True
    [record] = caplog.records
    assert record.getMessage() == "memory_review_fact_accounting_refused"
    assert "untargeted_changed" in record.violations  # type: ignore[attr-defined]
    assert record.applied_rows == 4 and "merge" in record.op_kinds  # type: ignore[attr-defined]
    assert "SECRET-FACT" not in caplog.text and "Prices in euros" not in caplog.text
