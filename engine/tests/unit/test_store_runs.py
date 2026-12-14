"""Conversation, message, run and run-event store round trips."""

from pathlib import Path

from maxd.providers.base import Done, Error, TextDelta
from maxd.store import ConversationStore, RunStore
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
