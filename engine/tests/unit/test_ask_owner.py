"""Rich replies v1.3: the ask_owner tool, its limits and the end of the turn."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

from maxd.agent.run_context import ConversationTaint, RunActivity, RunContext
from maxd.agent.tools.ask import AskOwner
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.api.run_execute import RunPlan, keep_event
from maxd.api.run_stream import stream_run
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    ProviderPrompt,
    StreamEvent,
    TextDelta,
    ToolCall,
)
from maxd.rich_items import (
    ITEMS_SCHEMA,
    QuestionItem,
    decode_items,
    question_fallback,
    stored_reply,
)
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore


def _run() -> RunContext:
    return RunContext("run-1", "ask_risky", None, "fixture-chat", ConversationTaint(False))


def _options() -> list[dict[str, object]]:
    return [
        {"id": "1", "label": "One plan", "description": "Writes the first plan."},
        {"id": "2", "label": "Another plan"},
    ]


def _arguments() -> dict[str, object]:
    return {"question": "Which one?", "options": _options()}


def _call(run: RunContext, arguments: dict[str, object]) -> ToolResult:
    return asyncio.run(AskOwner().call(run, cast(JsonObject, arguments)))


def test_full_auto_chat_refuses_a_clarifying_question_without_ending_the_run() -> None:
    """Task 577: full auto cannot present a clarification if the model asks anyway."""
    run = RunContext("full-auto-chat", "full_auto", None, "fixture-chat", ConversationTaint(False))
    result = _call(run, _arguments())
    assert result.is_error
    assert run.activity.items() == ()
    assert not run.activity.turn_ended()


def test_ask_owner_puts_one_question_on_the_run() -> None:
    run = _run()
    result = _call(run, _arguments())
    assert result.is_error is False
    assert result.text == "question presented; end the reply"
    items = run.activity.items()
    assert len(items) == 1
    question = items[0]
    assert isinstance(question, QuestionItem)
    assert question.id.startswith("call_")
    assert question.type == "question"
    assert question.question == "Which one?"
    assert [option.id for option in question.options] == ["1", "2"]
    assert question.options[0].description == "Writes the first plan."
    assert question.options[1].description == ""


def test_a_question_ends_the_turn() -> None:
    activity = RunActivity()
    assert activity.turn_ended() is False
    activity.end_turn()
    assert activity.turn_ended() is True


def test_a_question_takes_two_to_four_options() -> None:
    run = _run()
    one: dict[str, object] = {"question": "Which one?", "options": [_options()[0]]}
    five: dict[str, object] = {
        "question": "Which one?",
        "options": [
            {"id": "1", "label": "a"},
            {"id": "2", "label": "b"},
            {"id": "3", "label": "c"},
            {"id": "4", "label": "d"},
            {"id": "5", "label": "e"},
        ],
    }
    assert _call(run, one).is_error is True
    assert _call(run, five).is_error is True
    assert run.activity.items() == ()
    assert run.activity.turn_ended() is False


def test_a_blank_question_or_a_fifth_number_is_refused() -> None:
    run = _run()
    blank: dict[str, object] = {"question": "", "options": _options()}
    fifth: dict[str, object] = {
        "question": "Which one?",
        "options": [{"id": "1", "label": "a"}, {"id": "5", "label": "b"}],
    }
    assert _call(run, blank).is_error is True
    assert _call(run, fifth).is_error is True
    assert run.activity.items() == ()


def test_option_numbers_are_unique() -> None:
    run = _run()
    twice: dict[str, object] = {
        "question": "Which one?",
        "options": [{"id": "1", "label": "a"}, {"id": "1", "label": "b"}],
    }
    result = _call(run, twice)
    assert result.is_error is True
    assert "own number" in result.text
    assert run.activity.items() == ()


def test_a_reply_holds_one_question() -> None:
    run = _run()
    assert _call(run, _arguments()).is_error is False
    second = _call(run, _arguments())
    assert second.is_error is True
    assert second.text == "A reply holds one question."
    assert len(run.activity.items()) == 1


def test_the_fallback_lists_the_question_and_its_numbers() -> None:
    run = _run()
    _call(run, _arguments())
    question = run.activity.items()[0]
    assert isinstance(question, QuestionItem)
    assert question_fallback(question.question, question.options) == (
        "Which one? 1) One plan 2) Another plan"
    )
    text, items_json, schema = stored_reply("Pick one.", run.activity.items())
    assert text == "Pick one.\n\nWhich one? 1) One plan 2) Another plan"
    assert schema == ITEMS_SCHEMA
    assert decode_items(items_json, schema) == [question]


def test_a_reply_with_cards_and_a_question_keeps_both_fallbacks() -> None:
    run = _run()
    _call(run, _arguments())
    text, _, _ = stored_reply("Pick one.", run.activity.items())
    assert "Which one?" in text
    assert "2) Another plan" in text


class _QuestioningProvider:
    """Only the answer segment immediately introducing the question belongs in the reply."""

    def __init__(self, run: RunContext) -> None:
        self._run = run

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta("Earlier narration.")
        yield ToolCall("look", "browser_look")
        yield TextDelta("Before the question.")
        yield ToolCall("question", "ask_owner")
        result = await AskOwner().call(self._run, cast(JsonObject, _arguments()))
        assert result.is_error is False
        yield TextDelta("Text after the question.")
        yield Done()


def test_the_run_stops_at_the_question_and_drops_the_text_after_it(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    conversation = ConversationStore(settings.database_path).create_conversation("ask")
    record = RunStore(settings.database_path).create_run(conversation.id)
    run = RunContext(
        record.id, "ask_risky", None, record.require_conversation_id(), ConversationTaint(False)
    )
    plan = RunPlan(
        prompt=lambda: ProviderPrompt([ChatMessage("user", "Pick one")], "system"),
        access=None,
        keep=keep_event,
        choice=settings.claude_choice,
    )
    outcome = asyncio.run(stream_run(settings, _QuestioningProvider(run), run, plan, None))

    assert isinstance(outcome.event, Done)
    assert outcome.reply == "Before the question."
    assert len(outcome.items) == 1
    question = outcome.items[0]
    assert isinstance(question, QuestionItem)
    stored_text, items_json, schema = stored_reply(outcome.reply, outcome.items)
    assert stored_text == "Before the question.\n\nWhich one? 1) One plan 2) Another plan"
    assert decode_items(items_json, schema) == [question]
    assert "Text after the question." not in stored_text
