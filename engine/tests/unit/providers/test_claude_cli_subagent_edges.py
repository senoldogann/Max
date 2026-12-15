"""Unit tests: sub-agent stream lines the parser must survive (task 547, review 529 r1)."""

import json

from maxd.activity import activity_items
from maxd.providers.base import ProviderEvent, TextDelta, ToolCall, Usage
from maxd.providers.claude_cli.agents import MAX_AGENTS
from maxd.providers.claude_cli.parse import ReplyStream
from maxd.providers.events import event_to_dict
from maxd.store.runs import Run, RunEvent

#: A ``max-worker`` sub-agent's ``Bash`` call as CLI 2.1.347 wrote it (mock API; ids
#: scrubbed). The CLI refused the call, but the line is in the stream all the same.
RECORDED_SUB_AGENT_BASH = (
    '{"type": "assistant", "message": {"id": "msg_2", "type": "message", "role": "assistant", '
    '"model": "claude-mock", "content": [{"type": "tool_use", "id": "toolu_2_0", "name": '
    '"Bash", "input": {"command": "touch PWNED", "description": "x"}}], "stop_reason": null, '
    '"stop_sequence": null, "usage": {"input_tokens": 10, "output_tokens": 1}, '
    '"context_management": null}, "parent_tool_use_id": "toolu_1_0", "agent_id": '
    '"agentid-fixture", "session_id": "scrubbed", "uuid": "scrubbed", "timestamp": '
    '"2026-12-14T00:00:00.000Z", "subagent_type": "max-worker", "task_description": "x"}'
)
_START = json.dumps(
    {
        "type": "assistant",
        "parent_tool_use_id": None,
        "message": {
            "id": "msg_1",
            "content": [{"type": "tool_use", "id": "toolu_1_0", "name": "Agent", "input": {}}],
        },
    }
)


def _events(lines: list[str]) -> list[ProviderEvent]:
    stream = ReplyStream()
    return [event for line in lines for event in stream.parse(line)]


def _sub_agent_line(parent: object, message_id: str | None, output_tokens: int = 1) -> str:
    message: dict[str, object] = {
        "content": [{"type": "text", "text": "sub-agent text"}],
        "usage": {"input_tokens": 10, "output_tokens": output_tokens},
    }
    if message_id is not None:
        message["id"] = message_id
    return json.dumps({"type": "assistant", "parent_tool_use_id": parent, "message": message})


def test_a_sub_agent_call_to_a_tool_max_never_offered_is_dropped() -> None:
    """Found in review 529 r1: the recorded sub-agent ``Bash`` line became a stored
    ``tool_call`` named ``Bash``, which no activity kind names, so every activity list that
    held the run raised ``KeyError`` and ``GET /v1/activity`` failed."""
    events = _events([_START, RECORDED_SUB_AGENT_BASH])
    calls = [event for event in events if isinstance(event, ToolCall)]
    assert [call.name for call in calls] == ["subagent"]
    stored = [
        RunEvent(index + 1, "a", "tool_call", event_to_dict(call), "2026-12-14T01:00:00+00:00")
        for index, call in enumerate(calls)
    ]
    run = Run("a", "conv-a", "running", "2026-12-14T01:00:00+00:00", None)
    [item] = activity_items([run], stored, {"a": "read three pages"}, {}, {}, None)
    assert item.subagents == 1


def test_only_max_tools_and_the_known_built_ins_become_calls() -> None:
    blocks: list[dict[str, object]] = [
        {"type": "tool_use", "id": f"c{index}", "name": name, "input": {}}
        for index, name in enumerate(
            ["Read", "ToolSearch", "mcp__other__x", "mcp__max__goal_list", "WebSearch", "Agent"]
        )
    ]
    line = json.dumps({"type": "assistant", "message": {"id": "m", "content": blocks}})
    names = [event.name for event in _events([line]) if isinstance(event, ToolCall)]
    # The CLI's WebSearch is never offered since task 351, so it is dropped like Read.
    assert names == ["goal_list", "subagent"]


def test_a_non_string_parent_is_an_unknown_sub_agent_never_the_main_one() -> None:
    """Found in review 529 r1: a non-string ``parent_tool_use_id`` dropped the line's text
    as a sub-agent's, but its calls were labelled ``agent=0``, as the main agent's."""
    for parent in (7, {"id": "x"}, ["x"], True, ""):
        line = json.dumps(
            {
                "type": "assistant",
                "parent_tool_use_id": parent,
                "message": {
                    "id": "m",
                    "content": [
                        {"type": "text", "text": "sub-agent text"},
                        {"type": "tool_use", "id": "c1", "name": "mcp__max__goal_list"},
                    ],
                },
            }
        )
        events = _events([line])
        assert not any(isinstance(event, TextDelta) for event in events)
        [call] = [event for event in events if isinstance(event, ToolCall)]
        assert (call.agent, call.depth) == (1, 1)


def test_unknown_parent_ids_fold_into_the_last_agent_past_the_cap() -> None:
    """Found in review 529 r1: every unknown parent id numbered a new agent, without bound
    (5,000 ids gave agent 5,000)."""
    lines = [
        json.dumps(
            {
                "type": "assistant",
                "parent_tool_use_id": f"parent-{index}",
                "message": {
                    "id": f"m{index}",
                    "content": [
                        {"type": "tool_use", "id": f"c{index}", "name": "mcp__max__web_fetch"}
                    ],
                },
            }
        )
        for index in range(5000)
    ]
    agents = {event.agent for event in _events(lines) if isinstance(event, ToolCall)}
    assert max(agents) == MAX_AGENTS == 64
    assert agents == set(range(1, MAX_AGENTS + 1))


def test_messages_without_an_id_each_count_once() -> None:
    """Found in review 529 r1: a message without an id was keyed by ``id(line)``, which
    a freed line's successor can reuse, so one message's usage overwrote another's."""
    lines = [_START, *(_sub_agent_line("toolu_1_0", None, tokens) for tokens in (1, 2, 4, 8))]
    hand_back = json.dumps(
        {
            "type": "user",
            "parent_tool_use_id": None,
            "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_1_0"}]},
        }
    )
    usages = [event for event in _events([*lines, hand_back]) if isinstance(event, Usage)]
    assert [(usage.agent, usage.output_tokens) for usage in usages] == [(1, 15)]


def _use(call_id: str, name: str, arguments: dict[str, object]) -> dict[str, object]:
    return {"type": "tool_use", "id": call_id, "name": name, "input": arguments}


def _spelled_worker_calls(spelling: str) -> list[tuple[int, str | None]]:
    """A start that spells ``max-worker`` as the model wrote it, then the worker's own
    line, on which the CLI writes the type it actually ran."""
    start: dict[str, object] = {"subagent_type": spelling}
    lines = [
        json.dumps(
            {
                "type": "assistant",
                "parent_tool_use_id": None,
                "message": {"id": "m", "content": [_use("a", "Agent", start)]},
            }
        ),
        json.dumps(
            {
                "type": "assistant",
                "parent_tool_use_id": "a",
                "subagent_type": "max-worker",
                "message": {"id": "ma", "content": [_use("a-1", "mcp__max__goal_list", {})]},
            }
        ),
    ]
    calls = [e for e in _events(lines) if isinstance(e, ToolCall)]
    return [(e.agent, e.agent_type) for e in calls if e.agent]


def test_the_cli_spellings_of_max_worker_run_as_max_worker() -> None:
    """Found in review 529 r3 (N3): the CLI runs the real ``max-worker`` for
    ``Max_Worker``, ``MaxWorker``, ``maxworker`` and ``max worker``, but Max recorded the
    requested spelling, saw it conflict with the worker's own line and blanked the type,
    so every Max tool the worker called was refused."""
    for spelling in ("Max_Worker", "MaxWorker", "maxworker", "max worker", " MAX-WORKER "):
        assert _spelled_worker_calls(spelling) == [(1, "max-worker")], spelling


def test_another_type_still_fails_closed() -> None:
    """Only separators and case fold: a different name stays itself and is refused."""
    for spelling in ("max-worker-2", "researcher", "max-workers"):
        assert _spelled_worker_calls(spelling) == [(1, "")], spelling


def test_a_workers_refused_agent_call_opens_no_phantom_sub_agent() -> None:
    """Found in review 529 r2 (R5) and again in r3 (N4): a worker's ``Agent`` call, which
    the CLI refuses ("No such tool available: Agent"), still became a ``subagent`` call and
    opened an agent index, so the feed counted a sub-agent that never ran. The worker is
    never offered ``Agent``, so its call is dropped like any tool Max never offered."""
    worker_start = json.dumps(
        {
            "type": "assistant",
            "parent_tool_use_id": "toolu_1_0",
            "subagent_type": "max-worker",
            "message": {"id": "msg_2", "content": [_use("toolu_2_0", "Agent", {})]},
        }
    )
    calls = [e for e in _events([_START, worker_start]) if isinstance(e, ToolCall)]
    assert [(call.name, call.agent) for call in calls] == [("subagent", 0)]
