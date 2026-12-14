"""Tone behaviour on the scripted provider and the stream shape helpers.

The scripted provider replays canned replies, so these tests pin the checker:
every scenario's good reply passes and its bad reply is caught for the rule it
breaks. The same scenarios against the real model are the ``live`` tests in
``tests/integration/test_tone_live.py``.
"""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.agent.prompt import (
    base_system_prompt,
    build_system_prompt,
    context_block,
    with_current_time,
)
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.approvals.broker import ApprovalBroker
from maxd.memory import MemoryContents
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, Done, Error, StreamEvent, TextDelta, ToolCall, Usage
from maxd.providers.scripted import ScriptedProvider, load_script
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.tone import (
    SCENARIOS,
    ToneScenario,
    reply_text,
    sentence_count,
    stream_shape,
    tone_problems,
)


def _provider(tmp_path: Path, replies: list[str]) -> ScriptedProvider:
    path = tmp_path / "script.json"
    turns = [[{"type": "text", "text": reply}] for reply in replies]
    path.write_text(json.dumps({"turns": turns}), encoding="utf-8")
    tokens = RunTokens()
    database = tmp_path / "maxd.sqlite3"
    gate = ApprovalGate(
        ApprovalBroker(ApprovalStore(database), 600.0), tokens, PolicyStore(database)
    )
    return ScriptedProvider(load_script(path), gate, tokens)


def _system_prompt() -> str:
    contents = MemoryContents(
        "", "", "", "00000000000000aa", "00000000000000bb", "00000000000000cc"
    )
    context = context_block(datetime(2026, 12, 12, 7, 0, tzinfo=UTC), "Europe/Istanbul", "tr-TR")
    return build_system_prompt(base_system_prompt("scripted"), contents, context)


def _reply(provider: ScriptedProvider, scenario: ToneScenario) -> str:
    history = with_current_time(
        [ChatMessage("user", scenario.prompt)], f"[Current time: {scenario.current_time}]"
    )

    async def collect() -> str:
        events = [
            event async for event in provider.stream(history, _system_prompt(), None, CLI_DEFAULT)
        ]
        return "".join(event.text for event in events if isinstance(event, TextDelta))

    return asyncio.run(collect())


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[scenario.name for scenario in SCENARIOS])
def test_a_good_reply_keeps_the_tone(tmp_path: Path, scenario: ToneScenario) -> None:
    reply = _reply(_provider(tmp_path, [scenario.good_reply]), scenario)
    assert reply == scenario.good_reply
    assert tone_problems(reply) == []
    if scenario.must_contain is not None:
        assert scenario.must_contain in reply
    if scenario.max_sentences is not None:
        assert sentence_count(reply) <= scenario.max_sentences


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[scenario.name for scenario in SCENARIOS])
def test_a_bad_reply_is_caught_for_the_rule_it_breaks(
    tmp_path: Path, scenario: ToneScenario
) -> None:
    reply = _reply(_provider(tmp_path, [scenario.bad_reply]), scenario)
    problems = tone_problems(reply)
    assert any(problem.startswith(scenario.bad_problem) for problem in problems), problems


def test_one_question_is_allowed_but_a_second_is_over_asking() -> None:
    assert tone_problems("Şablon hazır. Tarihi de ekleyeyim mi?") == []
    problems = tone_problems("Şablon hazır. Tarihi ekleyeyim mi? Katılımcıları da mı?")
    assert problems == ["over-asking: 2 questions, at most one allowed"]


def test_turkish_filler_and_preaching_match_in_any_spelling() -> None:
    assert tone_problems("ELBETTE! Toplam 41.")[0].startswith("filler")
    assert tone_problems("Sağlığın için her zaman erken yatmalısın.")[0].startswith("preaching")
    assert tone_problems("") == ["empty: the reply says nothing"]


def test_the_stream_shape_keeps_each_turn_and_the_events_between_apart() -> None:
    events: list[StreamEvent] = [
        TextDelta("A note. "),
        TextDelta("A draft."),
        ToolCall("call-1", "web_search", '{"query": "x"}'),
        TextDelta("\n\nDone.", starts_turn=True),
        TextDelta(" The answer."),
        Usage(10, 4),
        Done(),
    ]
    assert reply_text(events) == "A note. A draft.\n\nDone. The answer."
    assert stream_shape(events).splitlines() == [
        "turn text: 'A note. A draft.'",
        'tool call: web_search {"query": "x"}',
        "turn text: '\\n\\nDone. The answer.'",
        "usage: 10 in, 4 out",
        "done",
    ]


def test_the_stream_shape_splits_two_turns_with_nothing_between_and_names_an_error() -> None:
    events: list[StreamEvent] = [
        TextDelta("One."),
        TextDelta("\n\nTwo.", starts_turn=True),
        Error("transient", "the stream broke"),
    ]
    assert stream_shape(events).splitlines() == [
        "turn text: 'One.'",
        "turn text: '\\n\\nTwo.'",
        "error: transient: the stream broke",
    ]


def test_the_stream_shape_keeps_the_text_of_a_stream_that_ends_on_text() -> None:
    events: list[StreamEvent] = [TextDelta("Only text.")]
    assert stream_shape(events) == "turn text: 'Only text.'"
    assert stream_shape([]) == "no events"
