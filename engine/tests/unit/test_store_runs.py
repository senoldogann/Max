"""Conversation, message, run and run-event store round trips."""

from pathlib import Path

from maxd.providers.base import Done, Error, TextDelta
from maxd.store import ConversationStore, RunStore
from maxd.store.chat_queue import accept_chat_message
from support.run_store import finish_run


def test_conversation_and_message_round_trip(tmp_path: Path) -> None:
    store = ConversationStore(tmp_path / "maxd.sqlite3")
    conversation = store.create_conversation("greeting")
    assert store.get_conversation(conversation.id) == conversation
    assert store.get_conversation("missing") is None

    store.add_message(conversation.id, "user", "hello")
    store.add_message(conversation.id, "assistant", "hi")
    messages = store.list_messages(conversation.id)
    assert [message.role for message in messages] == ["user", "assistant"]
    assert [message.text for message in messages] == ["hello", "hi"]

    listed = store.list_conversations(None)
    assert [item.id for item in listed] == [conversation.id]


def test_run_events_are_monotonic_and_resumable(tmp_path: Path) -> None:
    conversations = ConversationStore(tmp_path / "maxd.sqlite3")
    conversation = conversations.create_conversation(None)
    runs = RunStore(tmp_path / "maxd.sqlite3")
    run = runs.create_run(conversation.id)

    runs.append_event(run.id, TextDelta(text="Hello"))
    runs.append_event(run.id, TextDelta(text=" world"))
    finish_run(runs, run.id, Done())

    events = runs.list_events(run.id, 0)
    assert [event.type for event in events] == ["text_delta", "text_delta", "done"]
    first, second, third = (event.id for event in events)
    assert first < second < third
    resumed = runs.list_events(run.id, second)
    assert [event.id for event in resumed] == [third]
    assert resumed[0].data == {"type": "done"}
    assert runs.read_event(first) == TextDelta(text="Hello")
    assert runs.read_event(999999) is None

    finished = runs.get_run(run.id)
    assert finished is not None
    assert finished.status == "done"
    assert finished.finished_at is not None


def test_append_event_after_the_terminal_event_is_refused(tmp_path: Path) -> None:
    """Task 349 finding 6: no stream event may land after the terminal one."""

    conversations = ConversationStore(tmp_path / "maxd.sqlite3")
    conversation = conversations.create_conversation(None)
    runs = RunStore(tmp_path / "maxd.sqlite3")
    run = runs.create_run(conversation.id)
    assert runs.append_event(run.id, TextDelta(text="partial")) > 0
    assert runs.try_end_run(run.id, Error(code="interrupted", message="Stopped by the owner."))

    assert runs.append_event(run.id, TextDelta(text="late")) == 0
    assert [event.type for event in runs.list_events(run.id, 0)] == ["text_delta", "error"]


def test_try_end_queued_run_ends_only_a_queued_run(tmp_path: Path) -> None:
    """Task 587 (a): the held-waiting end write must not end a run
    that has started; a running row is left for its stop path."""
    conversations = ConversationStore(tmp_path / "maxd.sqlite3")
    conversation = conversations.create_conversation(None)
    runs = RunStore(tmp_path / "maxd.sqlite3")
    running = runs.create_run(conversation.id)
    event = Error(code="interrupted", message="Stopped by the owner.")
    assert not runs.try_end_queued_run(running.id, event)
    still = runs.get_run(running.id)
    assert still is not None and still.status == "running"
    assert runs.list_events(running.id, 0) == []

    queued_id = accept_chat_message(
        tmp_path / "maxd.sqlite3", conversation.id, "waiting", "fixture", None, ()
    )
    assert queued_id is not None
    assert runs.try_end_queued_run(queued_id, event)
    assert not runs.try_end_queued_run(queued_id, event)
    ended = runs.get_run(queued_id)
    assert ended is not None and ended.status == "error"
    assert [item.type for item in runs.list_events(queued_id, 0)] == ["error"]
