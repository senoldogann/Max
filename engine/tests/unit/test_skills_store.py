"""Task 236: saved skills are owner-reviewed data with pinned, immutable revisions."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest

from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message
from maxd.store.conversation_delete import delete_conversation
from maxd.store.db import connect, initialize_database
from maxd.store.skills import (
    SkillError,
    SkillStore,
    active_revision,
    invocation_pin,
    pin_invocation,
)

TITLE = "Daily notes"
BODY = "Summarize my notes.\nUse three bullets."
SLUG = "daily-notes"


@pytest.fixture
def store(tmp_path: Path) -> SkillStore:
    return SkillStore(tmp_path / "max.sqlite3")


def _add_chat(store: SkillStore, chat: str = "chat") -> None:
    initialize_database(store.path)
    with closing(connect(store.path)) as db, db:
        db.execute("INSERT INTO conversations (id, created_at) VALUES (?, 'now')", (chat,))


def _make_run(store: SkillStore, chat: str = "chat") -> str:
    _add_chat(store, chat)
    run = accept_chat_message(store.path, chat, "Review notes", "claude-subscription", None)
    assert run is not None
    assert claim_next_chat_message(store.path, chat) is not None
    return run


def _finish(store: SkillStore, run: str) -> None:
    with closing(connect(store.path)) as db, db:
        db.execute("UPDATE runs SET status = 'done' WHERE id = ?", (run,))


def test_review_exact_bytes_restart_and_disagreeing_replay(store: SkillStore) -> None:
    run = _make_run(store)
    proposal = store.propose(run, SLUG, TITLE, BODY)
    _finish(store, run)
    reopened = SkillStore(store.path)
    assert reopened.catalog() == []
    assert reopened.pending_references("chat") == {run: proposal.id}
    exact = reopened.proposal(proposal.id)
    assert exact is not None and exact.instructions == BODY
    with pytest.raises(SkillError, match="skill_digest_mismatch"):
        reopened.decide(proposal.id, "0" * 64, "approve")
    saved = reopened.decide(proposal.id, proposal.digest, "approve")
    assert saved == reopened.decide(proposal.id, proposal.digest, "approve")
    with pytest.raises(SkillError, match="skill_decision_conflict"):
        reopened.decide(proposal.id, proposal.digest, "decline")
    (skill,) = reopened.catalog()
    assert skill.id == saved.skill_id
    assert (skill.slug, skill.title, skill.instructions, skill.revision) == (SLUG, TITLE, BODY, 1)


def test_two_writers_can_save_only_one_revision(store: SkillStore) -> None:
    proposal = store.propose(_make_run(store), SLUG, TITLE, BODY)
    start = Barrier(2)

    def save() -> str | None:
        start.wait(timeout=10)
        return SkillStore(store.path).decide(proposal.id, proposal.digest, "approve").skill_id

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(save), pool.submit(save)
        left, right = first.result(), second.result()
    assert left is not None and left == right
    with closing(connect(store.path)) as db:
        assert db.execute("SELECT COUNT(*) FROM skill_revisions").fetchone() == (1,)


def test_decline_and_expiry_scrub_copy(store: SkillStore) -> None:
    run = _make_run(store)
    declined = store.propose(run, SLUG, TITLE, BODY, now=10.0)
    assert store.decide(declined.id, declined.digest, "decline", now=11.0).instructions is None
    with pytest.raises(SkillError):
        store.propose(run, SLUG, TITLE, BODY, now=12.0)
    expiring = store.propose(_make_run(store, "another"), SLUG, TITLE, BODY, now=10.0)
    with pytest.raises(SkillError, match="skill_proposal_unavailable"):
        store.decide(expiring.id, expiring.digest, "approve", now=expiring.expires_at)
    with closing(connect(store.path)) as db:
        assert db.execute(
            "SELECT status, slug, title, instructions FROM skill_proposals ORDER BY status"
        ).fetchall() == [("declined", None, None, None), ("expired", None, None, None)]
    assert store.catalog() == []


def test_source_chat_deletion_cascades_and_prevents_approval(store: SkillStore) -> None:
    run = _make_run(store)
    proposal = store.propose(run, SLUG, TITLE, BODY)
    _finish(store, run)
    assert delete_conversation(store.path, store.path.parent / "attachments", "chat") == "deleted"
    assert store.proposal(proposal.id) is None
    with pytest.raises(SkillError, match="skill_proposal_unavailable"):
        store.decide(proposal.id, proposal.digest, "approve")


def test_collision_stale_edit_delete_and_reserved_retired_slug(store: SkillStore) -> None:
    one = store.propose(_make_run(store, "one"), SLUG, TITLE, BODY)
    two = store.propose(_make_run(store, "two"), SLUG, "Do not replace", "Other body")
    store.decide(one.id, one.digest, "approve")
    with pytest.raises(SkillError, match="skill_slug_taken"):
        store.decide(two.id, two.digest, "approve")
    (original,) = store.catalog()
    assert original.instructions == BODY
    edited = store.edit(original.id, 1, TITLE, "New body")
    assert edited.revision == 2
    with pytest.raises(SkillError, match="skill_changed"):
        store.edit(original.id, 1, TITLE, "Stale edit")
    with pytest.raises(SkillError, match="skill_changed"):
        store.delete(original.id, 1)
    assert store.delete(original.id, 2) == store.delete(original.id, 2)
    assert store.catalog() == []
    with pytest.raises(SkillError, match="skill_slug_taken"):
        store.decide(two.id, two.digest, "approve")


def test_retire_cancels_waiting_run_and_keeps_dispatched_revision_until_terminal(
    store: SkillStore,
) -> None:
    source = _make_run(store, "source")
    p = store.propose(source, SLUG, TITLE, BODY)
    store.decide(p.id, p.digest, "approve")
    (skill,) = store.catalog()
    _add_chat(store)
    running = _pin(store, "running", skill.id)
    waiting = _pin(store, "waiting", skill.id)
    assert claim_next_chat_message(store.path, "chat") is not None
    assert store.edit(skill.id, 1, TITLE, "Replacement instructions").revision == 2
    store.delete(skill.id, 2)
    assert store.invocation_skill(running) == skill
    assert store.invocation_skill(waiting) is None
    assert claim_next_chat_message(store.path, "chat") is None
    with closing(connect(store.path)) as db:
        replay = invocation_pin(db, waiting)
        assert replay and replay.request_digest == "0" * 64 and replay.revision == 1
        assert db.execute("SELECT status FROM runs WHERE id = ?", (waiting,)).fetchone() == (
            "error",
        )
        assert (
            "interrupted"
            in db.execute("SELECT data FROM run_events WHERE run_id = ?", (waiting,)).fetchone()[0]
        )
        assert db.execute("SELECT revision FROM skill_revisions").fetchall() == [(1,)]
    _finish(store, running)
    assert store.invocation_skill(running) is None
    with closing(connect(store.path)) as db:
        assert db.execute("SELECT revision FROM skill_revisions").fetchall() == []


def _pin(store: SkillStore, text: str, skill_id: str) -> str:
    run = accept_chat_message(store.path, "chat", text, "claude-subscription", None)
    assert run is not None
    with closing(connect(store.path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        skill = active_revision(db, skill_id, 1)
        pin_invocation(db, run, skill.id, skill.revision, "0" * 64)
    return run


@pytest.mark.parametrize(
    ("slug", "title", "instructions"),
    [
        ("x", TITLE, BODY),
        ("DASH", TITLE, BODY),
        ("a-", TITLE, BODY),
        ("-a", TITLE, BODY),
        ("help", TITLE, BODY),
        (SLUG, "Unclear\ttitle", BODY),
        (SLUG, "a" * 81, BODY),
        (SLUG, TITLE, "a\x00b"),
        (SLUG, TITLE, "a\u202eb"),
        (SLUG, TITLE, "é" * 2049),
        (SLUG, TITLE, "api_key = example-value"),
    ],
)
def test_invalid_proposal_does_not_store_text(
    store: SkillStore, slug: str, title: str, instructions: str
) -> None:
    run = _make_run(store)
    with pytest.raises(SkillError, match="skill_invalid"):
        store.propose(run, slug, title, instructions)
    assert store.pending_references("chat") == {}


def test_pending_and_saved_caps_leave_open_drafts_intact(
    store: SkillStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("maxd.store.skills.MAX_PENDING", 1)
    monkeypatch.setattr("maxd.store.skills.MAX_SAVED", 1)
    first = store.propose(_make_run(store, "first"), SLUG, TITLE, BODY)
    next_run = _make_run(store, "next")
    with pytest.raises(SkillError, match="skill_limit"):
        store.propose(next_run, "next-notes", TITLE, BODY)
    initial = store.decide(first.id, first.digest, "approve")
    second = store.propose(next_run, "next-notes", TITLE, BODY)
    with pytest.raises(SkillError, match="skill_limit"):
        store.decide(second.id, second.digest, "approve")
    assert store.proposal(second.id) == second
    assert initial.skill_id is not None
    store.delete(initial.skill_id, 1)
    assert store.decide(second.id, second.digest, "approve").status == "approved"


def test_only_running_interactive_owner_message_can_source_a_proposal(store: SkillStore) -> None:
    _add_chat(store)
    waiting = accept_chat_message(store.path, "chat", "Review notes", "claude-subscription", None)
    assert waiting is not None
    with pytest.raises(SkillError, match="skill_proposal_unavailable"):
        store.propose(waiting, SLUG, TITLE, BODY)
    with closing(connect(store.path)) as db, db:
        db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at)"
            " VALUES ('agent-only', 'chat', 'running', 'now')"
        )
    with pytest.raises(SkillError, match="skill_proposal_unavailable"):
        store.propose("agent-only", SLUG, TITLE, BODY)


def test_review_does_not_normalize_text_or_print_instruction_bodies(store: SkillStore) -> None:
    first = store.propose(_make_run(store, "one"), SLUG, TITLE, BODY)
    second = store.propose(_make_run(store, "two"), SLUG, TITLE, BODY + " ")
    assert first.digest != second.digest
    assert first.instructions == BODY
    assert second.instructions == BODY + " "
    with pytest.raises(SkillError, match=r"^skill_digest_mismatch$"):
        store.decide(first.id, second.digest, "approve")
    assert "Summarize my notes" not in repr(first)
    approved = store.decide(first.id, first.digest, "approve")
    assert approved.skill_id is not None
    skill = store.get(approved.skill_id)
    assert skill is not None and skill.instructions == BODY
    assert "Summarize my notes" not in repr(skill)
    store.delete(skill.id, skill.revision)
    assert store.get(skill.id) is None
    # The original chat's card copy has its own lifecycle, independent of retirement.
    card = store.proposal(first.id)
    assert card is not None and card.instructions == BODY
