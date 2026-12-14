"""Task 236: a skill runs only as its own turn in an owner chat.

Found in review-419-r1: the owner-chat check read only the title kind, so a
schedule's dedicated home chat admitted a skill invocation and sourced a
proposal; and the steering claim took a queued ``/slug`` run into the
running reply as bare text, so the skill never ran.
"""

from contextlib import closing
from pathlib import Path

import pytest

from maxd.store.chat_queue import (
    SkillInvocation,
    accept_chat_message,
    claim_next_chat_message,
)
from maxd.store.chat_steering import claim_steered_messages
from maxd.store.db import connect, initialize_database
from maxd.store.schedule_home import create_dedicated_home
from maxd.store.skills import SkillError, SkillStore

_PROVIDER = "claude-subscription"


def _chat(path: Path, chat: str) -> None:
    with closing(connect(path)) as db, db:
        db.execute("INSERT INTO conversations (id, created_at) VALUES (?, 'now')", (chat,))


def _schedule_home(path: Path) -> str:
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        return create_dedicated_home(db, "Morning brief", "ask_risky", "now")


def _running(path: Path, chat: str, text: str = "Review notes") -> str:
    run = accept_chat_message(path, chat, text, _PROVIDER, None)
    assert run is not None
    assert claim_next_chat_message(path, chat) is not None
    return run


def _approved_skill(store: SkillStore) -> str:
    _chat(store.path, "source")
    run = _running(store.path, "source")
    proposal = store.propose(run, "brief", "Brief", "Summarize my day.")
    decided = store.decide(proposal.id, proposal.digest, "approve")
    assert decided.skill_id is not None
    return decided.skill_id


@pytest.fixture
def store(tmp_path: Path) -> SkillStore:
    path = tmp_path / "max.sqlite3"
    initialize_database(path)
    return SkillStore(path)


def test_schedule_home_chat_refuses_a_skill_invocation(store: SkillStore) -> None:
    skill_id = _approved_skill(store)
    home = _schedule_home(store.path)
    with pytest.raises(SkillError, match="skill_unavailable"):
        accept_chat_message(
            store.path, home, "/brief go", _PROVIDER, None, skill=SkillInvocation(skill_id, 1)
        )


def test_schedule_home_chat_cannot_source_a_proposal(store: SkillStore) -> None:
    home = _schedule_home(store.path)
    run = _running(store.path, home)
    with pytest.raises(SkillError, match="skill_proposal_unavailable"):
        store.propose(run, "brief", "Brief", "Summarize my day.")


def test_steering_stops_at_the_first_queued_skill_run(store: SkillStore) -> None:
    skill_id = _approved_skill(store)
    _chat(store.path, "chat")
    running = _running(store.path, "chat")
    note = accept_chat_message(store.path, "chat", "also check mail", _PROVIDER, None)
    skill_run = accept_chat_message(
        store.path, "chat", "/brief go", _PROVIDER, None, skill=SkillInvocation(skill_id, 1)
    )
    after = accept_chat_message(store.path, "chat", "and the weather", _PROVIDER, None)
    steered = claim_steered_messages(store.path, running)
    assert [item.run_id for item in steered] == [note]
    with closing(connect(store.path)) as db:
        rows = dict(
            db.execute(
                "SELECT id, status FROM runs WHERE id IN (?, ?)", (skill_run, after)
            ).fetchall()
        )
    assert rows == {skill_run: "queued", after: "queued"}
