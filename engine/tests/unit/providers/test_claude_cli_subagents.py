"""Unit tests: the claude stream parser follows the CLI's sub-agents (task 547).

``claude_subagent.jsonl`` is a real stream from Claude Code 2.1.347, recorded with one
sub-agent that called an MCP tool (``browser_navigate`` on a stub MCP server) and scrubbed
of ids and paths. It was recorded with ``CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1``, which
the provider sets, so the sub-agent ran in the foreground.
"""

import json
from pathlib import Path

import pytest

from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import Done, McpConnection, ProviderEvent, TextDelta, ToolCall, Usage
from maxd.providers.claude_cli.agents import MAX_AGENTS, AgentRef, AgentTracker
from maxd.providers.claude_cli.parse import SUBAGENT_TOOL, ReplyStream, build_command
from maxd.providers.claude_cli.provider import built_in_tools, child_env

_FIXTURE = Path(__file__).parent / "fixtures" / "claude_subagent.jsonl"
_MAIN_REPLY = 'The page title is "Example Domain."'


def _events(lines: list[str]) -> list[ProviderEvent]:
    stream = ReplyStream()
    return [event for line in lines for event in stream.parse(line)]


def _recorded() -> list[ProviderEvent]:
    return _events(_FIXTURE.read_text(encoding="utf-8").splitlines())


def _line(value: object) -> str:
    return json.dumps(value)


def _assistant(
    blocks: list[object], parent: str | None = None, message_id: str = "m", usage: object = None
) -> str:
    message: dict[str, object] = {"id": message_id, "content": blocks}
    if usage is not None:
        message["usage"] = usage
    return _line({"type": "assistant", "parent_tool_use_id": parent, "message": message})


def _use(call_id: str, name: str, arguments: object = None) -> dict[str, object]:
    return {"type": "tool_use", "id": call_id, "name": name, "input": arguments or {}}


def _result_line(call_id: str, parent: str | None = None, hand_back: object = None) -> str:
    line: dict[str, object] = {
        "type": "user",
        "parent_tool_use_id": parent,
        "message": {"content": [{"type": "tool_result", "tool_use_id": call_id, "content": "ok"}]},
    }
    if hand_back is not None:
        line["tool_use_result"] = hand_back
    return _line(line)


def _done(input_tokens: int = 10, output_tokens: int = 5) -> str:
    usage = {"input_tokens": input_tokens, "output_tokens": output_tokens}
    return _line({"type": "result", "is_error": False, "result": "", "usage": usage})


def test_the_recorded_sub_agent_call_is_agent_one_and_only_the_main_reply_streams() -> None:
    events = _recorded()
    calls = [event for event in events if isinstance(event, ToolCall)]
    assert [(call.name, call.agent, call.depth) for call in calls] == [
        ("subagent", 0, 0),
        ("browser_navigate", 1, 1),
    ]
    # The recording predates max-worker: its type is still read, so Max's own layer
    # refuses it instead of trusting the CLI's deny-list (review 529 r2).
    assert calls[1].agent_type == "general-purpose"
    assert json.loads(calls[1].arguments_json or "{}") == {"url": "https://example.com/"}
    reply = "".join(event.text for event in events if isinstance(event, TextDelta))
    assert reply == _MAIN_REPLY
    # The sub-agent's own report ("The page title is **Example Domain**.") never streams.
    assert "**" not in reply
    assert isinstance(events[-1], Done)


def test_the_recorded_run_counts_the_sub_agent_in_its_usage() -> None:
    """The run total is the CLI's own ``modelUsage``: summing the agents' line snapshots
    undercounted output, 242 against the CLI's 299 (found in review 529 r1)."""
    usages = [event for event in _recorded() if isinstance(event, Usage)]
    assert [usage.agent for usage in usages] == [1, None]
    sub_agent, total = usages
    assert sub_agent.depth == 1
    # Its one tool-asking message (input 3,961, output 24) plus the hand-back report it
    # wrote in the foreground (input 5,007, output 61), read from tool_use_result.
    assert (sub_agent.input_tokens, sub_agent.output_tokens) == (8968, 85)
    # The result line's modelUsage: fresh, cache-read and cache-written input, and output.
    assert (total.input_tokens, total.output_tokens) == (1268 + 10624 + 7094, 299)
    assert total.fresh_input_tokens == 1268
    assert (total.cache_read_tokens, total.cache_creation_tokens, total.num_turns) == (
        10624,
        7094,
        None,
    )


def test_sub_agent_text_and_deltas_never_reach_the_reply() -> None:
    events = _events(
        [
            _assistant([_use("agent-1", "Agent")]),
            _line(
                {
                    "type": "stream_event",
                    "parent_tool_use_id": "agent-1",
                    "event": {
                        "type": "content_block_delta",
                        "delta": {"type": "text_delta", "text": "sub-agent draft"},
                    },
                }
            ),
            _assistant([{"type": "text", "text": "sub-agent report"}], parent="agent-1"),
            _result_line("agent-1"),
            _assistant([{"type": "text", "text": "Main answer."}], message_id="m2"),
            _done(),
        ]
    )
    reply = "".join(event.text for event in events if isinstance(event, TextDelta))
    assert reply.strip() == "Main answer."


def test_agents_are_numbered_by_start_order_and_nest() -> None:
    events = _events(
        [
            _assistant([_use("a", "Agent"), _use("b", "Task")]),
            _assistant([_use("b-1", "mcp__max__goal_list")], parent="b"),
            _assistant([_use("a-1", "mcp__max__web_search", {"query": "q"})], parent="a"),
            _assistant([_use("a-nested", "Agent")], parent="a", message_id="m-a2"),
            _assistant([_use("n-1", "mcp__max__memory_recall")], parent="a-nested"),
            _assistant([_use("search", "ToolSearch")], parent="a-nested", message_id="m-n2"),
            _done(),
        ]
    )
    calls = [(e.id, e.name, e.agent, e.depth) for e in events if isinstance(e, ToolCall)]
    assert calls == [
        ("a", "subagent", 0, 0),
        ("b", "subagent", 0, 0),
        ("b-1", "goal_list", 2, 1),
        ("a-1", "web_search", 1, 1),
        # A worker's own start is refused by the CLI and dropped (review 529 r3, N4); a
        # line naming it as parent is still a sub-agent's, never the main agent's.
        ("n-1", "memory_recall", 3, 1),
    ]


def test_a_sub_agent_message_counts_once_and_its_report_only_when_unseen() -> None:
    usage = {"input_tokens": 100, "cache_read_input_tokens": 20, "output_tokens": 7}
    report = {"usage": {"input_tokens": 50, "output_tokens": 3}}
    events = _events(
        [
            _assistant([_use("a", "Agent"), _use("b", "Agent")]),
            # One message written as two lines carries its usage on both.
            _assistant([_use("a-1", "mcp__max__goal_list")], "a", "ma", usage),
            _assistant([_use("a-2", "mcp__max__goal_list")], "a", "ma", usage),
            _result_line("a", hand_back=report),
            # This sub-agent's last message was its text report: the hand-back is it.
            _assistant([{"type": "text", "text": "done"}], "b", "mb", usage),
            _result_line("b", hand_back=report),
            _done(),
        ]
    )
    usages = [(e.agent, e.input_tokens, e.output_tokens) for e in events if isinstance(e, Usage)]
    assert usages == [(1, 170, 10), (2, 120, 7), (None, 10 + 290, 5 + 17)]


def test_a_sub_agent_cut_off_before_reporting_still_counts_in_the_total() -> None:
    usage = {"input_tokens": 40, "output_tokens": 4}
    events = _events(
        [
            _assistant([_use("a", "Agent")]),
            _assistant([_use("a-1", "mcp__max__goal_list")], "a", "ma", usage),
            _done(),
        ]
    )
    [total] = [event for event in events if isinstance(event, Usage)]
    assert (total.agent, total.input_tokens, total.output_tokens) == (None, 50, 9)


def test_a_sub_agents_stream_type_travels_on_its_calls() -> None:
    """Found in review 529 r2: a future or renamed CLI type runs on its own prompt with
    Max's tools, so Max records the type from the start and from every sub-agent line."""
    events = _events(
        [
            _assistant([_use("a", "Agent", {"subagent_type": "Max-Worker"})]),
            _assistant([_use("a-1", "mcp__max__goal_list")], "a", "ma"),
            _assistant([_use("b", "Agent", {"subagent_type": "Researcher"})]),
            _assistant([_use("b-1", "mcp__max__goal_list")], "b", "mb"),
        ]
    )
    calls = [(e.name, e.agent, e.agent_type) for e in events if isinstance(e, ToolCall)]
    assert calls == [
        ("subagent", 0, None),
        ("goal_list", 1, "max-worker"),
        ("subagent", 0, None),
        ("goal_list", 2, "researcher"),
    ]


def test_a_sub_agent_line_names_its_type_when_the_start_did_not() -> None:
    """Found in review 529 r2: a stream may name a sub-agent only from its lines, so the
    type must also come from the first line, not just the starting call's input."""
    line = _line(
        {
            "type": "assistant",
            "parent_tool_use_id": "a",
            "subagent_type": "MAX-WORKER",
            "message": {"id": "ma", "content": [_use("a-1", "mcp__max__goal_list")]},
        }
    )
    [call] = [event for event in _events([line]) if isinstance(event, ToolCall)]
    assert (call.agent, call.agent_type) == (1, "max-worker")


def test_a_type_conflict_from_the_agent_fold_fails_closed() -> None:
    """Found in review 529 r2: past ``MAX_AGENTS`` a new start aliases onto the last
    agent's index; if that start names a different type, the index's type is blanked
    so Max refuses its calls instead of letting it ride on ``max-worker``."""
    tracker = AgentTracker()
    for number in range(1, MAX_AGENTS + 1):
        tracker.start(f"call-{number}", AgentRef(0, 0), "max-worker")
    tracker.start("call-overflow", AgentRef(0, 0), "researcher")
    assert tracker.type_of(MAX_AGENTS) == ""


@pytest.mark.parametrize(
    ("models", "totals"),
    [({}, (50, 9)), ({"parent": {"inputTokens": 40, "outputTokens": 9}}, (40, 9))],
)
def test_missing_model_breakdown_stays_unknown(models: object, totals: tuple[int, int]) -> None:
    """Found in review 529 r2: ``"modelUsage": {}`` summed to zero, so a run with a
    sub-agent reported no usage instead of the stream totals it had counted."""
    events = _events(
        [
            _assistant([_use("a", "Agent")]),
            _assistant(
                [_use("a-1", "mcp__max__goal_list")],
                "a",
                "ma",
                {"input_tokens": 40, "output_tokens": 4},
            ),
            _line(
                {
                    "type": "result",
                    "is_error": False,
                    "result": "",
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                    "num_turns": 2,
                    "modelUsage": models,
                }
            ),
        ]
    )
    [total] = [event for event in events if isinstance(event, Usage)]
    assert total.agent is None and (total.input_tokens, total.output_tokens) == totals
    assert (
        total.fresh_input_tokens is total.cache_creation_tokens is total.cache_read_tokens is None
    )
    assert total.num_turns is None


def _connection(sub_agents: bool) -> McpConnection:
    return McpConnection("http://127.0.0.1:8770/mcp", "token", sub_agents=sub_agents)


def _command(mcp: McpConnection | None) -> list[str]:
    url = mcp.url if mcp is not None else None
    return build_command(
        Path("claude"), Path("prompt"), url, CLI_DEFAULT, built_in_tools=built_in_tools(mcp)
    )


def _flag(command: list[str], name: str) -> list[str]:
    return command[command.index(name) + 1].split(",")


def test_a_chat_or_scheduled_run_may_start_sub_agents() -> None:
    command = _command(_connection(True))
    assert SUBAGENT_TOOL == "Agent"
    assert SUBAGENT_TOOL in _flag(command, "--tools")
    assert SUBAGENT_TOOL in _flag(command, "--allowedTools")


def test_a_text_job_gets_no_sub_agent_tool() -> None:
    """A tool-free text job has no MCP access at all, so it gets no built-in either."""
    command = _command(None)
    assert _flag(command, "--tools") == [""]
    assert "--allowedTools" not in command
    assert SUBAGENT_TOOL not in " ".join(command)


def test_a_run_without_sub_agents_gets_no_sub_agent_tool() -> None:
    """The memory tidy run and a skill run keep their tools to themselves."""
    command = _command(_connection(False))
    assert SUBAGENT_TOOL not in _flag(command, "--tools")
    assert SUBAGENT_TOOL not in _flag(command, "--allowedTools")


def test_sub_agents_run_in_the_foreground() -> None:
    """In the background the main agent ends its turn and the run would end at the first
    result line, killing the sub-agent (seen with CLI 2.1.347, task 547)."""
    assert child_env(None)["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"
    assert child_env(_connection(True))["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"
