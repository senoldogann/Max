"""Full-text approval rows (task 361): verbatim in ``full_text`` for a
client that gates Allow behind reading them, the old excerpt in
``details`` for every client, and fail-closed bounds. The full text
stays out of the summary and pushes: only its length rides there."""

from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.memory_card import full_text_refusal, untainted_write_refusal
from maxd.api.approvals import ApprovalFullTextRowOut, ApprovalOut, approval_out_for_client
from maxd.approvals.full_text import FULL_TEXT_LIMIT, supports_full_text
from maxd.approvals.presentation import (
    approval_presentation,
    presentation_from_json,
    presentation_json,
)
from maxd.approvals.summary import approval_summary, target_details
from maxd.approvals.types import ApprovalFullTextRow, ApprovalPresentation, ApprovalRequested
from maxd.memory.diff import LineChange, LineCounts, line_change
from maxd.providers.events import event_from_dict, event_to_dict

_LONG = "Always answer in Turkish.\n" * 40 + "Keep replies short.\u202e"


def _card() -> ApprovalPresentation:
    target = ToolTarget("", "memory_append", name="memory", text=_LONG)
    return approval_presentation("memory_append", "memory", target)


def test_a_memory_text_rides_verbatim_beside_the_excerpt() -> None:
    card = _card()
    assert card.full_text == (ApprovalFullTextRow("Text", _LONG),)
    excerpt = {d.label: d for d in card.details}["Text"]
    assert excerpt.kind == "detail"
    assert len(excerpt.value) == 280 and excerpt.value.endswith("…")
    assert "\u202e" not in excerpt.value


def test_a_diff_shows_added_and_removed_lines_verbatim() -> None:
    change = line_change("# Soul\nBe chatty.\n", "# Soul\nBe terse.\n\tIndented.  \n")
    target = ToolTarget("", "memory_write", name="soul", text="x", change=change)
    card = approval_presentation("memory_write", "memory", target)
    assert card.full_text == (
        ApprovalFullTextRow("Adds", "Be terse.\n\tIndented.  "),
        ApprovalFullTextRow("Removes", "Be chatty."),
    )
    assert {d.label for d in card.details} >= {"Change", "Adds", "Removes"}


def test_only_a_declaring_client_is_supported() -> None:
    assert supports_full_text({"x-max-capabilities": "approval-full-text"})
    assert supports_full_text({"x-max-capabilities": "other, approval-full-text"})
    assert not supports_full_text({})
    assert not supports_full_text({"x-max-capabilities": "approval-full-text-v2"})


def test_the_stored_form_round_trips_and_bounds_fail_closed() -> None:
    card = _card()
    assert presentation_from_json(presentation_json(card)) == card
    over = presentation_json(card)
    full_text = over["full_text"]
    assert isinstance(full_text, list) and isinstance(full_text[0], dict)
    full_text[0]["value"] = "x" * (FULL_TEXT_LIMIT + 1)
    assert presentation_from_json(over) is None


def test_an_over_bound_change_is_refused_before_the_gate() -> None:
    over = LineChange((), ("x" * (FULL_TEXT_LIMIT + 1),))
    assert full_text_refusal(over) is not None
    assert untainted_write_refusal("memory", over) is not None
    assert full_text_refusal(LineChange(("short",), ("also short",))) is None
    assert full_text_refusal(LineCounts(900, 2)) is None


def test_the_summary_and_target_details_carry_length_only() -> None:
    details = target_details(ToolTarget("", "memory_append", name="memory", text=_LONG))
    assert details["text_length"] == len(_LONG)
    assert "Always answer" not in approval_summary("memory", details)
    assert all("Always answer" not in str(value) for value in details.values())


def test_the_run_event_round_trips_a_full_text_row() -> None:
    event = ApprovalRequested(
        "a1",
        "memory",
        "Memory",
        categories=("memory",),
        full_text=(ApprovalFullTextRow("Adds", _LONG),),
    )
    assert event_from_dict(event_to_dict(event)) == event


def test_the_wire_field_is_omitted_without_the_capability() -> None:
    # Both approval routes answer through approval_out_for_client (task 361).
    rows = [ApprovalFullTextRowOut.model_validate(r) for r in _card().full_text]
    out = ApprovalOut.model_construct(full_text=rows)
    assert approval_out_for_client(out, True).model_dump()["full_text"][0]["value"] == _LONG
    assert "full_text" not in approval_out_for_client(out, False).model_dump()
