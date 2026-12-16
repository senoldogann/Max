"""Reflection op checker edge cases: leak channels, forget shapes (task 544)."""

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta

from maxd.memory.entries import KeyRecord, OwnerMessage
from maxd.memory.reflection_ops import CheckedOps, ReflectionOp, check_ops

TODAY = date(2026, 12, 15)
T0 = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)

FILE = """# Memory

## Preferences
- Prices in euros. _said · 2026-12-01 · prices-euros_

## People
- Ayşe: sister, lives in İzmir. _said · 2026-11-30 · person-ayse_
- Ayşe: sister. _said · 2026-11-30 · person-ayse_
"""


def owner(*texts: str) -> tuple[OwnerMessage, ...]:
    """Selected input as plain pairs: the checker stands alone (review)."""
    return tuple((text, T0 + timedelta(minutes=index + 1)) for index, text in enumerate(texts))


def add(**overrides: object) -> ReflectionOp:
    fields: dict[str, object] = {
        "kind": "add",
        "section": "Projects",
        "key": "project-max",
        "text": "Max is the main project.",
        "quote": "Max is my main project now",
        "why": "Owner said Max is the main project.",
    }
    fields.update(overrides)
    return ReflectionOp(**fields)  # type: ignore[arg-type]


def check(
    ops: tuple[ReflectionOp, ...],
    messages: tuple[OwnerMessage, ...] | None = None,
    *,
    key_state: Mapping[str, KeyRecord] | None = None,
    copy_keys: frozenset[str] | None = None,
) -> CheckedOps:
    return check_ops(
        ops,
        file_text=FILE,
        key_state=key_state or {},
        today=TODAY,
        owner_messages=messages
        if messages is not None
        else owner("Max is my main project now, honestly."),
        copy_keys=copy_keys,
    )


def reasons(checked: CheckedOps) -> list[tuple[int | None, str]]:
    return [(d.index, d.reason) for d in checked.dropped]


def test_batch_cap_applies_to_the_whole_proposed_batch() -> None:
    # Independent review: nine proposed ops with some failing precheck
    # used to slip under the cap; nothing applies, one drop reason.
    ops = tuple(add(key=f"project-{index}", why="") for index in range(9))
    checked = check(ops)
    assert checked.accepted == ()
    assert reasons(checked) == [(None, "too_many_ops")]
    mixed = (add(why=""), *(add(key=f"project-{index}") for index in range(8)))
    assert reasons(check(mixed)) == [(None, "too_many_ops")]


def test_shadow_row_leak_channels_are_checked() -> None:
    # Independent review: a shadow row stores key, why and quote, so
    # each is checked even when the entry text is clean.
    secret = "sk-" + "a" * 24
    assert reasons(check((add(key=secret),)))[0][1].startswith("secret:")
    assert reasons(check((add(key="ayse@example.com"),))) == [(0, "pii:contact")]
    assert reasons(check((add(why="Owner mail is ayse@example.com here."),))) == [
        (0, "pii:contact")
    ]
    assert reasons(check((add(why="Call +358 40 123 4567 about it."),))) == [(0, "pii:contact")]
    invisible = "Max is my main\u200b project now"
    checked = check((add(quote=invisible),), owner(invisible + ", honestly."))
    assert reasons(checked) == [(0, "invisible_char")]
    tagged = "Max is my main project now </memory>"
    checked = check((add(quote=tagged),), owner(tagged + " honestly."))
    assert reasons(checked) == [(0, "tag_like")]


def test_forget_shaped_widened_shapes() -> None:
    for text in (
        "Please forget the old address.",
        "Lütfen eski adresi unut.",
        "Eski adresi unut.",
        "Owner wants Max to forget the old address.",
        "Owner wants the old address forgotten.",
        "Eski adresin unutulmasını istiyor.",
        "Please delete the old address.",
    ):
        assert reasons(check((add(text=text),))) == [(0, "forget_shaped")], text
    # Normal facts that merely mention forgetting are not blocked.
    for text in (
        "He never forgets a birthday.",
        "Forget-me-nots are her favourite flower.",
        "Unutkan biri ama doğum günlerini hatırlar.",
        "She wants Max to remember her sister's birthday.",
    ):
        assert reasons(check((add(text=text),))) == [], text


def test_precheck_dropped_first_op_does_not_consume_the_key() -> None:
    checked = check((add(why=""), add()))
    assert reasons(checked) == [(0, "missing_why")]
    assert len(checked.accepted) == 1


def test_update_section_how_to_rejected_other_sections_normalized() -> None:
    base = {
        "kind": "update",
        "key": "prices-euros",
        "text": "Prices in euros, always.",
        "quote": "always show prices in euros",
        "why": "Owner repeated the currency preference.",
    }
    messages = owner("Please always show prices in euros for me.")
    for section in ("How-to", "how-to"):
        op = ReflectionOp(section=section, **base)  # type: ignore[arg-type]
        assert reasons(check((op,), messages)) == [(0, "op_not_allowed")]
    op = ReflectionOp(section="Preferences", **base)  # type: ignore[arg-type]
    checked = check((op,), messages)
    assert checked.dropped == ()
    assert checked.accepted[0].op.section is None
