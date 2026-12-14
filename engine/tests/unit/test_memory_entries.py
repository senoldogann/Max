"""Parsing MEMORY.md entries: only known-section and loose bullets address."""

import random

from maxd.memory.entries import derived_key, parse, prompt_copy, render

FILE = """# Memory

- Loose fact one
- Loose fact two _said · 2026-12-01 · not-a-tail-here_

## Preferences

- Prices in euros. _said · 2026-12-01 · prices-euros_
- Short answers
  - nested, not an entry
* star bullet, not an entry

## Notes

- under an unknown heading

## People

- Ayşe: sister, lives in İzmir. _said · 2026-11-30 · person-ayse_

```markdown
## Preferences
- inside a fence
```
"""


def test_entries_are_known_section_and_loose_bullets_only() -> None:
    parsed = parse(FILE)
    assert [(entry.key, entry.section) for entry in parsed.entries] == [
        (derived_key("Loose fact one"), None),
        ("not-a-tail-here", None),
        ("prices-euros", "Preferences"),
        (derived_key("Short answers"), "Preferences"),
        ("person-ayse", "People"),
    ]
    assert render(parsed) == FILE


def test_a_loose_line_with_a_tail_is_still_loose() -> None:
    # A tail before any ## heading does not make a section entry; the line
    # is loose and keeps its tail key.
    parsed = parse("- Fact. _work · 2026-12-01 · loose-key_\n")
    assert parsed.entries[0].key == "loose-key"
    assert parsed.entries[0].section is None
    assert not parsed.entries[0].derived


def test_an_invalid_tail_falls_back_to_a_derived_key() -> None:
    for line in (
        "- Fact. _said · 2026-13-01 · bad-date_\n",
        "- Fact. _said · 2026-12-01 · " + "k" * 41 + "_\n",
        "- Fact. _maybe · 2026-12-01 · bad-source_\n",
    ):
        entry = parse("## People\n" + line).entries[0]
        assert entry.derived
        assert entry.key == derived_key(entry.text)


def test_a_subheading_ends_the_section() -> None:
    parsed = parse("## People\n- One\n### Family\n- Two\n## Projects\n- Three\n")
    assert [entry.text for entry in parsed.entries] == ["One", "Three"]


def test_prompt_copy_shrinks_tails_to_keys() -> None:
    assert prompt_copy(FILE) == FILE.replace(
        "- Prices in euros. _said · 2026-12-01 · prices-euros_",
        "- Prices in euros. _prices-euros_",
    ).replace(
        "- Short answers\n",
        f"- Short answers _{derived_key('Short answers')}_\n",
    ).replace(
        "- Loose fact one\n",
        f"- Loose fact one _{derived_key('Loose fact one')}_\n",
    ).replace(
        "- Ayşe: sister, lives in İzmir. _said · 2026-11-30 · person-ayse_",
        "- Ayşe: sister, lives in İzmir. _person-ayse_",
    ).replace(
        "- Loose fact two _said · 2026-12-01 · not-a-tail-here_",
        "- Loose fact two _not-a-tail-here_",
    )


_BLOCKS = (
    "# Memory\n",
    "A paragraph the owner wrote.\n",
    "## Preferences\n",
    "## People\n",
    "## Notes\n",
    "### Detail\n",
    "- Prices in euros. _said · 2026-12-01 · prices-euros_\n",
    "- A tail-less fact\n",
    "- Ayşe: sister. _said · 2026-11-30 · person-ayse_\n",
    "  - nested bullet\n",
    "* star bullet\n",
    "| a | table |\n|---|---|\n| 1 | 2 |\n",
    "```\n## Preferences\n- fenced bullet\n```\n",
    "~~~\n- tilde fenced\n~~~\n",
    "\n",
    "Trailing spaces   \n",
    "- \n",
    "1. numbered\n",
)


def test_render_parse_is_identity_on_generated_markdown() -> None:
    for seed in range(300):
        rng = random.Random(seed)
        text = "".join(rng.choice(_BLOCKS) for _ in range(rng.randrange(0, 30)))
        if rng.random() < 0.5:
            text = text.rstrip("\n")
        assert render(parse(text)) == text, seed


def test_crlf_and_missing_final_newline_survive() -> None:
    text = "# Memory\r\n\r\n## People\r\n- Ayşe"
    parsed = parse(text)
    assert render(parsed) == text
    assert parsed.entries[0].text == "Ayşe"
    assert prompt_copy(text).endswith(f"- Ayşe _{derived_key('Ayşe')}_")
