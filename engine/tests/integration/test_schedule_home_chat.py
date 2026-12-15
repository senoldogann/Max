"""Every schedule runs in one home chat (task 566).

A one-off an owner run creates in chat X runs in X; everything else
gets a dedicated chat created with the schedule. Runs append to the
home as queued chat-queue records, so a busy home queues them and
their own approval mode survives the claim.
"""

import asyncio
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.agent.firing_frames import SCHEDULED_FIRING_FRAME
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.goals import GoalTools
from maxd.api.messages import message_responses
from maxd.api.routes import VERSION_FEATURES
from maxd.api.run_execute import RunPlan
from maxd.api.scheduled_launch import scheduled_claim
from maxd.model_choice import CLI_DEFAULT, ModelChoice, resolve_choice
from maxd.providers.base import ChatMessage, Done, ProviderPrompt
from maxd.schedules.due import DueSlot
from maxd.schedules.home import home_chat_id
from maxd.schedules.models import ApprovalMode, ScheduleSpec
from maxd.store import ConversationStore, RunStore, db, initialize_database, migrations
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message, finish_chat_message
from maxd.store.conversation_delete import delete_conversation
from maxd.store.goals import GoalStore, ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue, record_skipped_schedule
from support.gates import FullAutoGate
from support.run_stop import stop_launcher, stop_limits, stop_settings
from support.scheduler_fixture import RecordingProvider
from support.waits import HANG_GUARD_SECONDS

_NOW = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)
_AT = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def _once(prompt: str) -> ScheduleSpec:
    return ScheduleSpec(prompt=prompt, kind="once", run_at=_AT, approval_mode="ask_risky")


def _cron(prompt: str) -> ScheduleSpec:
    return ScheduleSpec(prompt=prompt, kind="cron", cron="0 9 * * *", approval_mode="ask_risky")


def _fire(store: ScheduleStore, schedule_id: str, at: datetime) -> str:
    schedule = store.get(schedule_id)
    assert schedule is not None
    run = enqueue(
        store.database_path,
        MessageRun(
            None, schedule.prompt, schedule.provider, schedule.approval_mode, DueSlot(schedule, at)
        ),
    )
    assert run is not None
    assert run.status == "queued"
    return run.require_conversation_id()


def test_home_rule_is_a_pure_function() -> None:
    assert home_chat_id("once", "x", "chat") == "x"
    assert home_chat_id("cron", "x", "chat") is None
    assert home_chat_id("once", None, None) is None
    assert home_chat_id("once", "x", "engine") is None
    assert home_chat_id("once", "x", "schedule") is None
    assert home_chat_id("once", "x", None) is None


def test_a_one_off_created_in_a_chat_runs_in_that_chat(tmp_path: Path) -> None:
    chats = ConversationStore(tmp_path / "maxd.sqlite3")
    chats.initialize()
    chat = chats.create_conversation("Main")
    schedules = ScheduleStore(chats.database_path)
    schedule = schedules.create_from_chat(_once("Remind me"), _NOW, chat.id)

    assert schedule.conversation_id == chat.id
    assert _fire(schedules, schedule.id, _AT) == chat.id
    summary = chats.get_conversation_summary(chat.id)
    assert summary is not None
    assert summary.kind == "chat" and summary.origin == "chat"
    [message] = chats.list_messages(chat.id)
    assert message.kind == "scheduled_event"
    assert message.run_id is not None
    claimed = claim_next_chat_message(chats.database_path, chat.id)
    assert claimed is not None
    assert claimed.id == message.run_id
    # The schedule's mode survives the claim, not the chat's full_auto.
    assert claimed.approval_mode == "ask_risky"


def test_recurring_runs_append_to_one_dedicated_chat(tmp_path: Path) -> None:
    chats = ConversationStore(tmp_path / "maxd.sqlite3")
    chats.initialize()
    chat = chats.create_conversation("Main")
    schedules = ScheduleStore(chats.database_path)
    schedule = schedules.create_from_chat(_cron("Summarize the day"), _NOW, chat.id)

    home = schedule.conversation_id
    assert home is not None and home != chat.id
    summary = chats.get_conversation_summary(home)
    assert summary is not None
    assert summary.kind == "schedule" and summary.origin == "scheduled"
    assert summary.title == "Summarize the day"
    assert summary.approval_mode == "ask_risky"
    homes = {_fire(schedules, schedule.id, _AT + timedelta(days=day)) for day in range(3)}
    assert homes == {home}
    messages = chats.list_messages(home)
    assert [message.text for message in messages] == ["Summarize the day"] * 3
    assert all(message.kind == "scheduled_event" for message in messages)


def test_settings_idea_scheduled_and_engine_creates_get_dedicated_chats(
    tmp_path: Path,
) -> None:
    chats = ConversationStore(tmp_path / "maxd.sqlite3")
    chats.initialize()
    chat = chats.create_conversation("Main")
    engine = chats.engine_conversation("Generate ideas", "ideas")
    schedules = ScheduleStore(chats.database_path)

    # Settings and idea accepts create with no calling chat.
    from_settings = schedules.create(_once("From settings"), _NOW)
    # A scheduled run's create passes no calling chat.
    from_scheduled = schedules.create_from_chat(_once("From a run"), _NOW, None)
    # An engine job's chat is not an owner chat.
    from_engine = schedules.create_from_chat(_once("From tidy"), _NOW, engine.id)
    # A recurring schedule from an owner chat is dedicated too.
    recurring = schedules.create_from_chat(_cron("Weekly"), _NOW, chat.id)

    homes = {
        from_settings.conversation_id,
        from_scheduled.conversation_id,
        from_engine.conversation_id,
        recurring.conversation_id,
    }
    assert len(homes) == 4
    assert chat.id not in homes and engine.id not in homes
    for home in homes:
        assert home is not None
        summary = chats.get_conversation_summary(home)
        assert summary is not None and summary.kind == "schedule"


def test_a_deleted_home_is_recreated_by_the_next_run(tmp_path: Path) -> None:
    chats = ConversationStore(tmp_path / "maxd.sqlite3")
    chats.initialize()
    schedules = ScheduleStore(chats.database_path)
    schedule = schedules.create(_cron("Daily brief"), _NOW)
    home = schedule.conversation_id
    assert home is not None

    assert delete_conversation(chats.database_path, tmp_path / "attachments", home) == "deleted"
    stored = schedules.get(schedule.id)
    assert stored is not None and stored.conversation_id is None

    new_home = _fire(schedules, schedule.id, _AT)
    assert new_home != home
    stored = schedules.get(schedule.id)
    assert stored is not None and stored.conversation_id == new_home
    summary = chats.get_conversation_summary(new_home)
    assert summary is not None and summary.kind == "schedule"


def test_a_busy_home_queues_the_run_and_keeps_its_mode(tmp_path: Path) -> None:
    chats = ConversationStore(tmp_path / "maxd.sqlite3")
    chats.initialize()
    chat = chats.create_conversation("Main")
    schedules = ScheduleStore(chats.database_path)
    schedule = schedules.create_from_chat(_once("Remind me"), _NOW, chat.id)
    owner_run_id = accept_chat_message(
        chats.database_path, chat.id, "Working on it", "claude-subscription", None, ()
    )
    assert owner_run_id is not None
    owner = claim_next_chat_message(chats.database_path, chat.id)
    assert owner is not None and owner.id == owner_run_id

    _fire(schedules, schedule.id, _AT)
    # The home is busy: the scheduled run waits in its queue.
    assert claim_next_chat_message(chats.database_path, chat.id) is None
    assert finish_chat_message(chats.database_path, owner, Done(), "Done.")
    claimed = claim_next_chat_message(chats.database_path, chat.id)
    assert claimed is not None
    assert claimed.schedule_id == schedule.id
    assert claimed.approval_mode == "ask_risky"


def test_the_slot_is_consumed_once_when_the_row_is_stored(tmp_path: Path) -> None:
    db = tmp_path / "maxd.sqlite3"
    initialize_database(db)
    schedules = ScheduleStore(db)
    schedule = schedules.create(_cron("Daily brief"), _NOW)
    due = DueSlot(schedule, _AT)
    message = MessageRun(None, schedule.prompt, schedule.provider, "ask_risky", due)

    run = enqueue(db, message)
    assert run is not None and run.status == "queued"
    assert enqueue(db, message) is None


def test_a_skipped_one_off_appends_to_the_home_chat(tmp_path: Path) -> None:
    chats = ConversationStore(tmp_path / "maxd.sqlite3")
    chats.initialize()
    chat = chats.create_conversation("Main")
    schedules = ScheduleStore(chats.database_path)
    schedule = schedules.create_from_chat(_once("Too late"), _NOW, chat.id)

    assert record_skipped_schedule(chats.database_path, DueSlot(schedule, _AT))
    [message] = chats.list_messages(chat.id)
    assert message.kind == "scheduled_event"
    assert message.run_status == "error"


def test_the_tool_result_names_the_home_chat(tmp_path: Path) -> None:
    chats = ConversationStore(tmp_path / "maxd.sqlite3")
    chats.initialize()
    chat = chats.create_conversation("Main")
    schedules = ScheduleStore(chats.database_path)
    tools = GoalTools(
        GoalStore(chats.database_path),
        FullAutoGate(),
        schedules,
        provider="claude-subscription",
        owner_zone=lambda: "Europe/Helsinki",
        now=lambda: _NOW,
    ).registry()
    owner = RunContext("owner-run", "full_auto", None, chat.id, ConversationTaint(False))
    scheduled = RunContext(
        "scheduled-run", "ask_risky", "some-schedule", chat.id, ConversationTaint(False)
    )

    async def scenario() -> None:
        one_off = await tools.call(
            owner,
            "schedule_create",
            {"prompt": "Remind me", "kind": "once", "run_at": _AT.isoformat()},
        )
        assert not one_off.is_error
        assert "Its run will appear in this chat." in one_off.text
        recurring = await tools.call(
            owner,
            "schedule_create",
            {"prompt": "Summarize the week", "kind": "cron", "cron": "0 9 * * 1"},
        )
        assert not recurring.is_error
        assert "new chat named 'Summarize the week'" in recurring.text
        from_scheduled = await tools.call(
            scheduled,
            "schedule_create",
            {"prompt": "Follow up", "kind": "once", "run_at": _AT.isoformat()},
        )
        assert not from_scheduled.is_error
        assert "new chat named 'Follow up'" in from_scheduled.text
        homes = {schedule.conversation_id for schedule in schedules.list(None)}
        assert chat.id in homes and len(homes) == 3

    asyncio.run(scenario())


def test_migration_24_adds_the_home_pointer_and_message_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped[:23])
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at, kind)"
            " VALUES ('home', 'Brief', '2026-12-13', 'schedule')"
        )
        connection.execute(
            "INSERT INTO schedules (id, prompt, kind, cron, timezone, needs_desktop,"
            " approval_mode, provider, enabled, created_at) VALUES ('s1', 'Brief',"
            " 'cron', '0 9 * * *', 'Europe/Helsinki', 0, 'ask_risky',"
            " 'claude-subscription', 1, '2026-12-13')"
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('m1', 'home', 'user', 'Brief', '2026-12-13')"
        )
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
    db.initialize_database(path)

    with sqlite3.connect(path) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        # No backfill: an old schedule is homeless until its next run,
        # and an old message has no kind.
        assert connection.execute("SELECT conversation_id FROM schedules").fetchone() == (None,)
        assert connection.execute("SELECT kind FROM messages").fetchone() == (None,)
        connection.execute("UPDATE schedules SET conversation_id = 'home'")
        connection.execute("DELETE FROM messages")
        connection.execute("DELETE FROM conversations WHERE id = 'home'")
        assert connection.execute("SELECT conversation_id FROM schedules").fetchone() == (None,)
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO conversations (id, created_at) VALUES ('c2', '2026-12-14')"
            )
            connection.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at, kind)"
                " VALUES ('m2', 'c2', 'user', 'Hi', '2026-12-14', 'owner')"
            )


def test_restart_resume_claims_a_queued_scheduled_run_with_its_plan(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        schedules = ScheduleStore(settings.database_path)
        schedule = schedules.create(_cron("Daily brief"), _NOW)
        # Stored queued, then the engine restarts before any claim.
        _fire(schedules, schedule.id, _AT)
        provider = RecordingProvider()
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            launcher.resume_queue()
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await asyncio.gather(*launcher.tasks)
        finally:
            await launcher.close()
        [run] = RunStore(settings.database_path).list_runs(schedule.conversation_id or "")
        assert run.status == "done" and run.schedule_id == schedule.id
        # The scheduled plan, not the chat one: the firing frame is on
        # the newest turn the provider saw.
        assert SCHEDULED_FIRING_FRAME in provider.raw_messages[-1][-1].text

    asyncio.run(scenario())


def test_the_sixth_run_history_drops_the_first_turn(tmp_path: Path) -> None:
    chats = ConversationStore(tmp_path / "maxd.sqlite3")
    chats.initialize()
    schedules = ScheduleStore(chats.database_path)
    schedule = schedules.create(_cron("Daily brief"), _NOW)
    home = schedule.conversation_id
    assert home is not None
    claimed = None
    for day in range(6):
        _fire(schedules, schedule.id, _AT + timedelta(days=day))
        claimed = claim_next_chat_message(chats.database_path, home)
        assert claimed is not None
        if day < 5:
            assert finish_chat_message(chats.database_path, claimed, Done(), f"brief {day + 1}")
            owner_id = accept_chat_message(
                chats.database_path, home, f"owner note {day + 1}", "claude-subscription", None, ()
            )
            assert owner_id is not None
            owner = claim_next_chat_message(chats.database_path, home)
            assert owner is not None
            assert finish_chat_message(chats.database_path, owner, Done(), "noted")
    assert claimed is not None
    seen: list[ChatMessage] = []
    choices: list[ModelChoice] = []

    def plan(
        zone: Callable[[], str],
        history: list[ChatMessage],
        chat_mode: ApprovalMode | None,
        scheduled: bool,
        choice: ModelChoice,
    ) -> RunPlan:
        seen.extend(history)
        choices.append(choice)
        return RunPlan(lambda: ProviderPrompt(history, ""), None, lambda event: event, choice)

    scheduled_claim(
        chats.database_path,
        claimed,
        "claude-subscription",
        lambda: None,
        plan,
        lambda schedule: resolve_choice(
            CLI_DEFAULT,
            schedule.model if schedule is not None else None,
            schedule.effort if schedule is not None else None,
        ),
    )
    # The claim resolves the schedule's pinned model/effort (none here).
    assert choices == [CLI_DEFAULT]
    texts = [message.text for message in seen]
    # Five scheduled turns kept (the sixth run's own included); the
    # first brief and its owner note are outside the window.
    assert texts.count("Daily brief") == 5
    assert "brief 1" not in texts and "owner note 1" not in texts
    assert "brief 5" in texts and "owner note 5" in texts
    assert texts[-1] == "Daily brief"


def test_the_wire_marks_scheduled_turns_and_the_home(tmp_path: Path) -> None:
    chats = ConversationStore(tmp_path / "maxd.sqlite3")
    chats.initialize()
    chat = chats.create_conversation("Main")
    chats.add_message(chat.id, "user", "Owner words")
    schedules = ScheduleStore(chats.database_path)
    schedule = schedules.create_from_chat(_once("Remind me"), _NOW, chat.id)
    _fire(schedules, schedule.id, _AT)

    conversation = chats.get_conversation(chat.id)
    assert conversation is not None
    responses = message_responses(chats, RunStore(chats.database_path), conversation, {})
    by_text = {response.text: response for response in responses}
    assert by_text["Remind me"].kind == "scheduled_event"
    assert by_text["Owner words"].kind is None
    # Omitted, not null, on an owner message: old apps see no new key.
    assert "kind" not in by_text["Owner words"].model_dump()
    assert by_text["Remind me"].model_dump()["kind"] == "scheduled_event"
    assert schedule.model_dump(mode="json")["conversation_id"] == chat.id
    assert "schedule_home_chat" in VERSION_FEATURES
