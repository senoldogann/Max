"""Every way an IDENTITY.md write is refused writes nothing (review-423).

The real gate, broker, policy and memory tools on an isolated store: a
scheduled run, a Block on either category, a change too large for the
card, a stale revision, and content over the 8 KB cap.
"""

import asyncio
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.memory import IDENTITY_MAX_BYTES
from maxd.store.policy import CategoryId
from support.standing_memory_fixture import StandingMemoryFixture


def _renamed(fixture: StandingMemoryFixture) -> str:
    return fixture.identity_text().replace("**Name:** Max", "**Name:** Pax")


def test_a_scheduled_run_cannot_write_identity(tmp_path: Path) -> None:
    """Found by review-423: the refusal paths of an IDENTITY.md write had no
    tests; a scheduled run is refused before any card and names IDENTITY.md."""

    async def scenario() -> None:
        fixture = StandingMemoryFixture(tmp_path)
        before = fixture.identity_text()
        run = RunContext(
            "scheduled-run", "full_auto", "schedule-1", "fixture-chat", ConversationTaint(False)
        )
        result = await fixture.tools.call(
            run, "memory_write", fixture.identity_write(_renamed(fixture))
        )
        assert result.is_error and "Scheduled runs cannot write memory" in result.text
        assert result.refusal is not None and result.refusal.title_args.file == "IDENTITY.md"
        assert fixture.identity_text() == before
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


@pytest.mark.parametrize("category", ["memory", "system_settings"])
def test_either_block_refuses_an_identity_write(tmp_path: Path, category: CategoryId) -> None:
    """Found by review-423: a Block on Memory or System settings refuses an
    IDENTITY.md write without a card, like a SOUL.md write."""

    async def scenario() -> None:
        fixture = StandingMemoryFixture(tmp_path)
        before = fixture.identity_text()
        fixture.policy.patch(category, "block", fixture.policy.read().revision)
        result = await fixture.tools.call(
            fixture.run(), "memory_write", fixture.identity_write(_renamed(fixture))
        )
        assert result.is_error and f"Blocked by permissions: {category}" in result.text
        assert fixture.identity_text() == before
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_a_change_too_large_for_the_card_is_refused_before_any_card(tmp_path: Path) -> None:
    """Found by review-423: an IDENTITY.md change the card cannot show in
    full is refused as unshowable, before any card, and writes nothing."""

    async def scenario() -> None:
        fixture = StandingMemoryFixture(tmp_path)
        before = fixture.identity_text()
        content = before + "- **Story:** " + "a long line " * 40 + "\n"
        assert len(content.encode("utf-8")) <= IDENTITY_MAX_BYTES
        result = await fixture.tools.call(
            fixture.run(), "memory_write", fixture.identity_write(content)
        )
        assert result.is_error and "too large for the owner to see" in result.text
        assert "IDENTITY.md" in result.text
        assert result.refusal is not None and result.refusal.reason == "unshowable"
        assert fixture.identity_text() == before
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_a_stale_revision_writes_nothing_and_hands_back_the_current_text(
    tmp_path: Path,
) -> None:
    """Found by review-423: an IDENTITY.md write from a revision the owner
    has since changed writes nothing and returns the file as it is now."""

    async def scenario() -> None:
        fixture = StandingMemoryFixture(tmp_path)
        stale = fixture.identity_write(_renamed(fixture))
        owner_edit = fixture.identity_text().replace("**Name:** Max", "**Name:** Rex")
        (tmp_path / "IDENTITY.md").write_text(owner_edit, encoding="utf-8")
        result = await fixture.tools.call(fixture.run(), "memory_write", stale)
        assert result.is_error and "changed since you read it" in result.text
        assert "**Name:** Rex" in result.text
        assert fixture.identity_text() == owner_edit
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_identity_over_8_kb_is_refused_with_a_clear_error(tmp_path: Path) -> None:
    """Found by review-423: IDENTITY.md had only the 64 KB cap every memory
    file has; it rides in every prompt, so over 8 KB is refused, not cut."""

    async def scenario() -> None:
        fixture = StandingMemoryFixture(tmp_path)
        before = fixture.identity_text()
        content = before + "x" * IDENTITY_MAX_BYTES
        result = await fixture.tools.call(
            fixture.run(), "memory_write", fixture.identity_write(content)
        )
        assert result.is_error and "IDENTITY.md must be at most 8 KB" in result.text
        assert "Nothing was written" in result.text
        assert fixture.identity_text() == before
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())
