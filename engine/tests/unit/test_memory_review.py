"""decide_review and loose_fingerprint: the review pass's pure gate (task 546)."""

from datetime import UTC, datetime, timedelta

from maxd.memory.entries import derived_key, parse
from maxd.memory.files import MEMORY_BUDGET_BYTES
from maxd.memory.review import (
    REVIEW_COOLDOWN,
    REVIEW_DAILY_LIMIT,
    REVIEW_PROMPT_VERSION,
    ReviewDecision,
    decide_review,
    loose_fingerprint,
)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
OVER = MEMORY_BUDGET_BYTES + 1
UNDER = MEMORY_BUDGET_BYTES - 1


def decide(**overrides: object) -> ReviewDecision:
    fields: dict[str, object] = {
        "size_bytes": OVER,
        "loose": None,
        "reviewed_loose": None,
        "in_flight": False,
        "policy": "allow",
        "passes_today": 0,
        "last_finished": None,
        "now": NOW,
    }
    fields.update(overrides)
    return decide_review(**fields)  # type: ignore[arg-type]


def test_review_constants_are_the_decided_literals() -> None:
    # Pinned literally so a constant change cannot pass by moving both
    # the code and the tests that reference the constant.
    assert timedelta(minutes=10) == REVIEW_COOLDOWN
    assert REVIEW_DAILY_LIMIT == 2
    assert REVIEW_PROMPT_VERSION == 1


def test_over_budget_starts_and_at_budget_does_not() -> None:
    assert decide().kind == "start_over_budget"
    assert decide().starts
    assert decide(size_bytes=MEMORY_BUDGET_BYTES).kind == "not_needed"
    assert decide(size_bytes=UNDER).kind == "not_needed"


def test_unreviewed_loose_lines_start_under_budget() -> None:
    decision = decide(size_bytes=UNDER, loose="abc", reviewed_loose=None)
    assert decision.kind == "start_loose_lines"
    assert decision.starts


def test_reviewed_loose_lines_do_not_start_again() -> None:
    assert decide(size_bytes=UNDER, loose="abc", reviewed_loose="abc").kind == "not_needed"
    # A changed loose set is a new set and is reviewed once more.
    assert decide(size_bytes=UNDER, loose="def", reviewed_loose="abc").kind == "start_loose_lines"


def test_empty_loose_fingerprint_means_no_loose_lines() -> None:
    assert decide(size_bytes=UNDER, loose="", reviewed_loose=None).kind == "not_needed"
    assert decide(size_bytes=UNDER, loose="", reviewed_loose="abc").kind == "not_needed"
    # An empty stored fingerprint reviews nothing: a real set still starts.
    assert decide(size_bytes=UNDER, loose="abc", reviewed_loose="").kind == "start_loose_lines"


def test_not_needed_beats_in_flight_policy_cap_and_cooldown() -> None:
    decision = decide(
        size_bytes=UNDER,
        in_flight=True,
        policy="block",
        passes_today=REVIEW_DAILY_LIMIT,
        last_finished=NOW - timedelta(minutes=1),
    )
    assert decision.kind == "not_needed"
    assert not decision.starts


def test_over_budget_wins_over_loose_lines() -> None:
    assert decide(loose="abc").kind == "start_over_budget"
    # Already-reviewed loose lines never mask an over-budget file.
    assert decide(loose="abc", reviewed_loose="abc").kind == "start_over_budget"


def test_in_flight_skips_before_every_other_reason() -> None:
    decision = decide(
        in_flight=True,
        policy="block",
        passes_today=REVIEW_DAILY_LIMIT,
        last_finished=NOW - timedelta(minutes=1),
    )
    assert decision.kind == "skip_in_flight"
    assert not decision.starts


def test_ask_and_block_skip() -> None:
    assert decide(policy="ask").kind == "skip_policy"
    assert decide(policy="block").kind == "skip_policy"
    # A policy skip is named even inside the cooldown and at the cap, so
    # the caller logs the policy reason the lead asked for.
    decision = decide(
        policy="ask",
        passes_today=REVIEW_DAILY_LIMIT,
        last_finished=NOW - timedelta(minutes=1),
    )
    assert decision.kind == "skip_policy"


def test_daily_cap_skips_at_the_limit() -> None:
    assert decide(passes_today=REVIEW_DAILY_LIMIT - 1).kind == "start_over_budget"
    assert decide(passes_today=REVIEW_DAILY_LIMIT).kind == "skip_daily_cap"
    assert decide(passes_today=REVIEW_DAILY_LIMIT + 3).kind == "skip_daily_cap"
    # The cap is named before the cooldown when both apply.
    capped = decide(passes_today=REVIEW_DAILY_LIMIT, last_finished=NOW - timedelta(minutes=1))
    assert capped.kind == "skip_daily_cap"


def test_cooldown_skips_with_the_remaining_gap() -> None:
    finished = NOW - timedelta(minutes=4)
    decision = decide(last_finished=finished)
    assert decision.kind == "skip_cooldown"
    assert decision.retry_after == REVIEW_COOLDOWN - timedelta(minutes=4)


def test_cooldown_ends_exactly_at_the_gap() -> None:
    assert decide(last_finished=NOW - REVIEW_COOLDOWN).kind == "start_over_budget"
    just_inside = NOW - REVIEW_COOLDOWN + timedelta(seconds=1)
    assert decide(last_finished=just_inside).kind == "skip_cooldown"


def test_future_finish_stamp_clamps_retry_after_to_the_cooldown() -> None:
    # A clock that moved backwards must not stretch the wait past one
    # cooldown, however far in the future the stamp sits.
    for ahead in (timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)):
        decision = decide(last_finished=NOW + ahead)
        assert decision.kind == "skip_cooldown"
        assert decision.retry_after == timedelta(minutes=10)


def test_no_skip_carries_a_retry_after_except_cooldown() -> None:
    for decision in (
        decide(),
        decide(size_bytes=UNDER),
        decide(in_flight=True),
        decide(policy="ask"),
        decide(passes_today=REVIEW_DAILY_LIMIT),
    ):
        assert decision.retry_after is None


FILE = """# Memory

- Lives in Helsinki
- Likes sauna

## Preferences
- Prices in euros. _said · 2026-12-01 · prices-euros_
"""


def test_loose_fingerprint_names_only_loose_lines() -> None:
    fingerprint = loose_fingerprint(parse(FILE).entries)
    assert fingerprint is not None
    # Sectioned entries do not move the fingerprint.
    changed = FILE.replace("Prices in euros.", "Prices in EUR.")
    assert loose_fingerprint(parse(changed).entries) == fingerprint
    # Order in the file does not matter; the set is what is named.
    swapped = FILE.replace(
        "- Lives in Helsinki\n- Likes sauna", "- Likes sauna\n- Lives in Helsinki"
    )
    assert loose_fingerprint(parse(swapped).entries) == fingerprint


def test_loose_fingerprint_changes_with_the_set() -> None:
    fingerprint = loose_fingerprint(parse(FILE).entries)
    added = FILE.replace("- Likes sauna\n", "- Likes sauna\n- Drinks coffee\n")
    assert loose_fingerprint(parse(added).entries) != fingerprint
    removed = FILE.replace("- Likes sauna\n", "")
    assert loose_fingerprint(parse(removed).entries) != fingerprint


def test_edited_tailed_loose_line_is_a_new_set() -> None:
    # The key survives the edit, so key-only hashing would call this
    # reviewed; key+text hashing re-reviews the edited line.
    tailed = "- Lives in Helsinki _said · 2026-12-01 · lives-helsinki_\n"
    edited = "- Lives in Espoo _said · 2026-12-01 · lives-helsinki_\n"
    assert parse(tailed).entries[0].key == parse(edited).entries[0].key
    assert loose_fingerprint(parse(edited).entries) != loose_fingerprint(parse(tailed).entries)


def test_duplicate_loose_lines_collapse_to_a_set() -> None:
    duplicated = FILE.replace("- Likes sauna\n", "- Likes sauna\n- Likes sauna\n")
    assert loose_fingerprint(parse(duplicated).entries) == loose_fingerprint(parse(FILE).entries)


def test_no_loose_lines_have_no_fingerprint() -> None:
    text = "## Preferences\n- Prices in euros. _said · 2026-12-01 · prices-euros_\n"
    assert loose_fingerprint(parse(text).entries) is None
    assert loose_fingerprint(()) is None


def test_loose_keys_are_the_derived_keys_ops_target() -> None:
    entries = parse(FILE).entries
    loose = [entry for entry in entries if entry.section is None]
    assert [entry.key for entry in loose] == [
        derived_key("Lives in Helsinki"),
        derived_key("Likes sauna"),
    ]
