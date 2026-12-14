"""Task 543 review, round 3 (review-543-r3): forget takes only what was forgotten.

One regression test per finding: a forget blanking the history and
backup lines of another live key holding the same text, the backup
scrub's substring rule deleting unrelated entry lines, a quote lifting
a forget through a longer word, and every remove skipping the
stale-evidence check.
"""

import sqlite3
from datetime import timedelta
from pathlib import Path

from maxd.agent.tools.registry import JsonObject
from maxd.memory.backups import back_up, scrub_backups
from maxd.memory.entry_content import quote_carries
from support.memory_review import BASE, add, edit, forget, history_texts, owner, setup

TEA = "# Memory\n\n## Preferences\n\n- Likes green tea. _said · 2026-12-01 · tea_\n"
PET = "# Memory\n\n## About you\n\n- Has a cat. _said · 2026-12-01 · pet_\n"
CITY = "# Memory\n\n## About you\n\n- Lives in Helsinki. _said · 2026-12-01 · home-city_\n"


def _update(key: str, text: str) -> JsonObject:
    return {"kind": "update", "key": key, "text": text, "source": "said"}


def test_forget_keeps_another_live_key_holding_the_same_text(tmp_path: Path) -> None:
    """review-543-r3 finding 1: forgetting drinks blanked tea's history and backup."""
    files, registry = setup(tmp_path, TEA)
    owner(tmp_path, "I like green tea, in the morning too", BASE - timedelta(hours=1))
    assert not edit(registry, [add("drinks", "Likes green tea.", "Preferences")]).is_error
    for text in ("Likes green tea in the morning.", "Likes green tea."):
        assert not edit(registry, [_update("tea", text)]).is_error
    backups = tmp_path / "backups"
    back_up(backups, "memory", files.snapshot("memory").data, BASE)
    owner(tmp_path, "forget the drinks entry", BASE + timedelta(hours=1))
    result = forget(registry, "drinks")
    assert not result.is_error, result.text
    assert "still kept under tea" in result.text and "out of memory" not in result.text
    memory = files.read().memory
    assert "· tea_" in memory and "· drinks_" not in memory
    assert "Likes green tea in the morning." in history_texts(tmp_path)
    (copy,) = backups.glob("MEMORY-*.md")
    kept = copy.read_text(encoding="utf-8")
    assert "· tea_" in kept and "· drinks_" not in kept
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        stones = connection.execute(
            "SELECT key_only FROM memory_tombstones WHERE kind = 'forget'"
        ).fetchall()
    assert stones == [(1,)]


def test_forget_of_a_text_held_nowhere_else_still_says_it_is_gone(tmp_path: Path) -> None:
    """review-543-r3 finding 1: the plain forget reply and cross-key blanking stay."""
    _, registry = setup(tmp_path, CITY)
    owner(tmp_path, "forget my city", BASE)
    result = forget(registry, "home-city")
    assert "out of memory, its history and its backups" in result.text, result.text
    assert not any("Helsinki" in text for text in history_texts(tmp_path))


def test_scrub_substring_rule_spares_unrelated_entry_lines(tmp_path: Path) -> None:
    """review-543-r3 finding 2: entries containing a forgotten text were deleted."""
    directory = tmp_path / "backups"
    copy = (
        "# Memory\n\n## About you\n\n"
        "- Works at Acme. _said · 2026-12-01 · job_\n"
        "- Works at Acme. Before that at Initech for ten years. _said · 2026-12-01 · career_\n"
        "- Notes: Likes tea. Hates coffee. _said · 2026-12-01 · drinks_\n"
        "Some prose: Likes tea. in a loose note\n"
    )
    back_up(directory, "memory", copy.encode(), BASE)
    scrub_backups(directory, ("Works at Acme.", "Likes tea."), frozenset({"job"}))
    (kept,) = directory.glob("MEMORY-*.md")
    text = kept.read_text(encoding="utf-8")
    assert "· job_" not in text and "loose note" not in text
    assert "· career_" in text and "· drinks_" in text


def test_lift_needs_the_text_as_whole_words(tmp_path: Path) -> None:
    """review-543-r3 finding 3: "has a catapult" lifted the forgotten "Has a cat."."""
    assert not quote_carries("my neighbour has a catapult in the yard", "Has a cat.")
    assert quote_carries("yes, she has a cat, a grey one", "Has a cat.")
    files, registry = setup(tmp_path, PET)
    owner(tmp_path, "forget my pet", BASE - timedelta(hours=1))
    assert not forget(registry, "pet").is_error
    owner(tmp_path, "my neighbour has a catapult in the yard", BASE + timedelta(hours=1))
    result = edit(registry, [add("pet", "Has a cat.", quote="has a catapult")])
    assert result.is_error and "forgotten" in result.text, result.text
    assert "Has a cat." not in files.read().memory


def test_outdated_remove_on_older_evidence_is_stale(tmp_path: Path) -> None:
    """review-543-r3 finding 4: an outdated remove skipped the stale check."""
    files, registry = setup(tmp_path, CITY)
    owner(tmp_path, "I live in Oslo now", BASE + timedelta(hours=2))
    assert not edit(registry, [add("city", "Lives in Oslo.")]).is_error
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        _ = connection.execute("DELETE FROM messages")
    owner(tmp_path, "that city is outdated", BASE - timedelta(hours=2))
    outdated = edit(registry, [{"kind": "remove", "key": "city", "reason": "outdated"}])
    assert outdated.is_error and "stale_evidence" in outdated.text, outdated.text
    assert "Oslo" in files.read().memory
    assert not forget(registry, "city").is_error
    assert "Oslo" not in files.read().memory
