"""apply_ops: refusal order, writer rules, tail rules."""

from datetime import UTC, date, datetime, timedelta

from maxd.memory.entries import derived_key, key_hash, line_hash
from maxd.memory.entry_ops import Applied, KeyRecord, Op, apply_ops

TODAY = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

FILE = """# Memory

- Lives in Helsinki

## Preferences
- Prices in euros. _said · 2026-12-01 · prices-euros_

## People
- Ayşe: sister, lives in İzmir. _said · 2026-11-30 · person-ayse_
- Mehmet: brother. _work · 2026-12-10 · person-mehmet_
"""


def keyed(key: str, text: str) -> tuple[tuple[str, str], ...]:
    return ((key, line_hash(text)),)


def run(ops: tuple[Op, ...], actor: str = "chat", text: str = FILE, **kwargs: object) -> Applied:
    return apply_ops(text, ops, {}, TODAY, actor=actor, **kwargs)  # type: ignore[arg-type]


def add(**overrides: object) -> Op:
    fields: dict[str, object] = {
        "kind": "add",
        "section": "Projects",
        "key": "project-max",
        "text": "Max is the main project.",
        "source": "said",
        "evidence_at": NOW,
    }
    fields.update(overrides)
    return Op(**fields)  # type: ignore[arg-type]


def test_add_creates_a_missing_heading_in_order() -> None:
    applied = run((add(section="Routines", key="market", text="Market on Sundays."),))
    assert applied.dropped == ()
    assert applied.text.index("## People") < applied.text.index("## Routines")
    assert "- Market on Sundays. _said · 2026-12-14 · market_" in applied.text


def test_add_into_an_existing_section_appends_after_its_entries() -> None:
    applied = run((add(section="Preferences", key="short", text="Short answers."),))
    lines = applied.text.splitlines()
    assert lines.index("- Short answers. _said · 2026-12-14 · short_") == (
        lines.index("- Prices in euros. _said · 2026-12-01 · prices-euros_") + 1
    )


def test_update_normalizes_a_loose_line_under_its_derived_key() -> None:
    key = derived_key("Lives in Helsinki")
    op = Op(
        "update",
        key=key,
        text="Lives in Espoo.",
        source="said",
        bases=keyed(key, "Lives in Helsinki"),
        evidence_at=NOW,
    )
    applied = run((op,))
    assert f"- Lives in Espoo. _said · 2026-12-14 · {key}_" in applied.text


def test_a_loose_line_moves_unchanged_and_keeps_its_derived_key() -> None:
    key = derived_key("Lives in Helsinki")
    op = Op(
        "move", key=key, section="About you", bases=keyed(key, "Lives in Helsinki"), evidence_at=NOW
    )
    applied = run((op,))
    assert "## About you\n- Lives in Helsinki\n" in applied.text


def test_a_tailed_line_moves_byte_identical() -> None:
    op = Op(
        "move",
        key="person-ayse",
        section="Projects",
        bases=keyed("person-ayse", "Ayşe: sister, lives in İzmir."),
        evidence_at=NOW,
    )
    applied = run((op,))
    assert (
        applied.text.count("- Ayşe: sister, lives in İzmir. _said · 2026-11-30 · person-ayse_") == 1
    )
    assert applied.text.index("## Projects") < applied.text.index("person-ayse")


def test_merge_tail_takes_the_newest_date_and_said_wins() -> None:
    op = Op(
        "merge",
        keys=("person-ayse", "person-mehmet"),
        key="siblings",
        section="People",
        text="Ayşe and Mehmet are siblings.",
        bases=keyed("person-ayse", "Ayşe: sister, lives in İzmir.")
        + keyed("person-mehmet", "Mehmet: brother."),
    )
    applied = run((op,), actor="review")
    assert "- Ayşe and Mehmet are siblings. _said · 2026-12-10 · siblings_" in applied.text


def test_merge_of_tail_less_lines_gets_said_and_today() -> None:
    text = "## People\n- Ayşe is my sister\n- Mehmet is my brother\n"
    keys = (derived_key("Ayşe is my sister"), derived_key("Mehmet is my brother"))
    op = Op(
        "merge",
        keys=keys,
        key="siblings",
        section="People",
        text="Ayşe and Mehmet are siblings.",
        bases=keyed(keys[0], "Ayşe is my sister") + keyed(keys[1], "Mehmet is my brother"),
    )
    applied = run((op,), actor="review", text=text)
    assert "- Ayşe and Mehmet are siblings. _said · 2026-12-14 · siblings_" in applied.text


def test_a_review_update_keeps_the_original_tail() -> None:
    op = Op(
        "update",
        key="prices-euros",
        text="Prices in EUR.",
        source="work",
        bases=keyed("prices-euros", "Prices in euros."),
    )
    applied = run((op,), actor="review")
    assert "- Prices in EUR. _said · 2026-12-01 · prices-euros_" in applied.text


def test_unchanged_update_drops_and_writes_nothing() -> None:
    op = Op(
        "update",
        key="prices-euros",
        text="Prices in euros.",
        source="said",
        bases=keyed("prices-euros", "Prices in euros."),
        evidence_at=NOW,
    )
    applied = run((op, add()))
    assert applied.dropped[0].reason == "unchanged"
    assert "project-max" in applied.text


def test_chat_is_all_or_nothing_and_names_the_refusal() -> None:
    bad = add(key="secret-key", text="The key is sk-abc123def456")
    applied = run((add(), bad))
    assert applied.text == FILE and applied.rows == ()
    assert [(d.index, d.reason) for d in applied.dropped] == [(1, "secret:prefix")]


def test_background_writers_drop_the_refused_op_and_keep_the_rest() -> None:
    quote = "Max is the main project, remember that"
    good = add(quote=quote)
    bad = add(key="secret-key", text="The key is sk-abc123def456", quote=quote)
    applied = run((bad, good), actor="reflection", owner_messages=((quote, NOW),))
    assert "project-max" in applied.text
    assert [(d.index, d.reason) for d in applied.dropped] == [(0, "secret:prefix")]


def test_structural_refusals() -> None:
    cases: list[tuple[Op, str, str]] = [
        (
            Op(
                "merge",
                keys=("a", "b"),
                key="c",
                section="People",
                text="x",
                bases=keyed("a", "x") + keyed("b", "y"),
                evidence_at=NOW,
            ),
            "chat",
            "op_not_allowed",
        ),
        (
            Op(
                "remove",
                key="prices-euros",
                reason="forget",
                bases=keyed("prices-euros", "Prices in euros."),
                evidence_at=NOW,
            ),
            "reflection",
            "op_not_allowed",
        ),
        (add(source="work", quote="Max is the main project ok"), "reflection", "op_not_allowed"),
        (add(section="How-to", quote="Max is the main project ok"), "reflection", "op_not_allowed"),
        (add(section="Notes"), "chat", "unknown_section"),
        (add(key="Bad Key"), "chat", "bad_key"),
        (
            Op(
                "update",
                key="nope",
                text="x",
                source="said",
                bases=keyed("nope", "x"),
                evidence_at=NOW,
            ),
            "chat",
            "unknown_key",
        ),
        (add(key="prices-euros"), "chat", "key_exists"),
        (add(text="x" * 241), "chat", "too_long"),
        (add(text="one\ntwo"), "chat", "not_one_line"),
        (Op("add", section="People"), "chat", "bad_shape"),
    ]
    for op, actor, reason in cases:
        applied = run((op,), actor=actor, owner_messages=(("Max is the main project ok", NOW),))
        assert applied.text == FILE, (op, reason)
        assert applied.dropped[0].reason == reason, (op, applied.dropped)


def test_too_many_ops_refuses_the_batch() -> None:
    ops = tuple(add(key=f"key-{index}") for index in range(6))
    applied = run(ops)
    assert applied.text == FILE
    assert [d.reason for d in applied.dropped] == ["too_many_ops"]


def test_ambiguous_derived_key_refuses_every_op() -> None:
    text = "## People\n- Same fact\n- Same fact\n"
    key = derived_key("Same fact")
    op = Op("remove", key=key, reason="duplicate", bases=keyed(key, "Same fact"), evidence_at=NOW)
    applied = run((op,), text=text)
    assert applied.dropped[0].reason == "ambiguous_key"
    assert applied.text == text


def test_stale_base_and_not_in_your_copy() -> None:
    stale = Op(
        "update",
        key="prices-euros",
        text="Prices in EUR.",
        source="said",
        bases=keyed("prices-euros", "Prices in dollars."),
        evidence_at=NOW,
    )
    assert run((stale,)).dropped[0].reason == "stale_base"
    fresh = Op(
        "update",
        key="prices-euros",
        text="Prices in EUR.",
        source="said",
        bases=keyed("prices-euros", "Prices in euros."),
        evidence_at=NOW,
    )
    applied = run((fresh,), copy_keys=frozenset({"person-ayse"}))
    assert applied.dropped[0].reason == "not_in_your_copy"


def test_stale_evidence() -> None:
    state = {key_hash("prices-euros"): KeyRecord(last_evidence_at=NOW)}
    op = Op(
        "update",
        key="prices-euros",
        text="Prices in EUR.",
        source="said",
        bases=keyed("prices-euros", "Prices in euros."),
        evidence_at=NOW - timedelta(hours=1),
    )
    applied = apply_ops(FILE, (op,), state, TODAY, actor="chat")
    assert applied.dropped[0].reason == "stale_evidence"


def test_forgotten_key_needs_a_newer_quote() -> None:
    state = {
        key_hash("project-max"): KeyRecord(
            tombstone_kind="forget", forgotten_at=NOW - timedelta(days=1)
        )
    }
    refused = apply_ops(
        FILE, (add(evidence_at=NOW - timedelta(days=2)),), state, TODAY, actor="chat"
    )
    assert refused.dropped[0].reason == "forgotten"
    quote = "Max is the main project, save it again"
    lifted = apply_ops(
        FILE, (add(quote=quote),), state, TODAY, actor="chat", owner_messages=((quote, NOW),)
    )
    assert lifted.dropped == ()
    assert "project-max" in lifted.text


def test_reflection_before_a_forget_is_refused_whatever_the_key() -> None:
    state = {key_hash("someone-else"): KeyRecord(tombstone_kind="forget", forgotten_at=NOW)}
    quote = "Max is the main project, remember"
    op = add(quote=quote, evidence_at=NOW - timedelta(hours=1))
    applied = apply_ops(
        FILE,
        (op,),
        state,
        TODAY,
        actor="reflection",
        owner_messages=((quote, NOW - timedelta(hours=1)),),
    )
    assert applied.dropped[0].reason == "forgotten"


def test_needs_quote_and_quote_not_found() -> None:
    email = add(section="People", key="person-ayse-mail", text="Ayşe: ayse@example.com")
    assert run((email,)).dropped[0].reason == "needs_quote"
    quote = "Ayşe'nin maili ayse@example.com, kaydet"
    assert (
        run(
            (
                add(
                    section="People",
                    key="person-ayse-mail",
                    text="Ayşe: ayse@example.com",
                    quote=quote,
                ),
            ),
            owner_messages=((quote, NOW),),
        ).dropped
        == ()
    )
    assert (
        run(
            (add(section="Projects", key="mail", text="Mail ayse@example.com", quote=quote),),
            owner_messages=((quote, NOW),),
        )
        .dropped[0]
        .reason
        == "needs_quote"
    )
    assert (
        run(
            (
                add(
                    section="People",
                    key="m",
                    text="Ayşe: ayse@example.com",
                    quote="maili kaydet lütfen hemen",
                ),
            ),
            owner_messages=(("maili kaydet lütfen hemen", NOW),),
        )
        .dropped[0]
        .reason
        == "quote_not_found"
    )
    assert (
        run(
            (add(section="People", key="m", text="Ayşe: ayse@example.com", quote=quote),),
            owner_messages=(("something else entirely", NOW),),
        )
        .dropped[0]
        .reason
        == "quote_not_found"
    )
    verb = add(section="Preferences", key="invoices", text="Forward invoices to accounting.")
    assert run((verb,)).dropped[0].reason == "needs_quote"


def test_reflection_ops_always_carry_a_quote() -> None:
    applied = run((add(),), actor="reflection")
    assert applied.dropped[0].reason == "needs_quote"


def test_review_update_and_merge_may_not_grow_the_text() -> None:
    longer = Op(
        "update",
        key="prices-euros",
        text="Prices are always in euros.",
        source="said",
        bases=keyed("prices-euros", "Prices in euros."),
    )
    assert run((longer,), actor="review").dropped[0].reason == "too_long"
    merge = Op(
        "merge",
        keys=("person-ayse", "person-mehmet"),
        key="siblings",
        section="People",
        text="x" * 100,
        bases=keyed("person-ayse", "Ayşe: sister, lives in İzmir.")
        + keyed("person-mehmet", "Mehmet: brother."),
    )
    assert run((merge,), actor="review").dropped[0].reason == "too_long"


def test_remove_records_the_reason() -> None:
    op = Op(
        "remove",
        key="prices-euros",
        reason="forget",
        bases=keyed("prices-euros", "Prices in euros."),
        evidence_at=NOW,
    )
    applied = run((op,))
    assert "prices-euros" not in applied.text
    assert applied.rows[0].reason == "forget"


def test_add_after_a_fenced_block_stays_outside_the_fence() -> None:
    text = "## How-to\n- Old way. _work · 2026-12-01 · old-way_\n\n```\n# comment\n```\n"
    op = add(section="How-to", key="new-way", text="New way.", source="work")
    applied = run((op,), text=text)
    assert applied.text.index("```\n# comment\n```") < applied.text.index("new-way")


def test_add_hidden_by_an_unclosed_fence_is_refused() -> None:
    """Dot audit (task 729): an unclosed Markdown fence made add report
    success for an entry no parse could address, so forget then said
    unknown_key. The op must refuse and leave the document intact."""
    text = (
        "## Preferences\n"
        "- Prices in euros. _said · 2026-12-01 · prices-euros_\n\n"
        "```\n"
        "owner notes, fence never closed\n"
    )
    applied = run((add(section="Preferences", key="tea", text="Likes tea."),), text=text)
    assert applied.rows == ()
    assert applied.dropped[0].reason == "not_parseable"
    assert applied.text == text
    forget = Op(
        "remove", key="tea", reason="forget", bases=keyed("tea", "Likes tea."), evidence_at=NOW
    )
    assert run((forget,), text=applied.text).dropped[0].reason == "unknown_key"


def test_add_for_a_missing_section_hidden_by_an_unclosed_fence_is_refused() -> None:
    """Dot audit (task 729): same round-trip rule when the heading itself
    would land inside the unclosed fence."""
    text = "## Preferences\n- Prices in euros. _said · 2026-12-01 · prices-euros_\n\n~~~\nnotes\n"
    applied = run((add(section="Projects", key="project-max"),), text=text)
    assert applied.rows == ()
    assert applied.dropped[0].reason == "not_parseable"
    assert applied.text == text
