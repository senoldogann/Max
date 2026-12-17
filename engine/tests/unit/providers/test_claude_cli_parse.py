"""Parsing the Claude Code CLI's stream-json output, with lines shaped like real runs."""

import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from maxd.model_choice import CLI_DEFAULT, ModelChoice
from maxd.providers.base import ChatMessage, Done, Error, TextDelta, ToolCall, ToolResult, Usage
from maxd.providers.claude_cli import build_command, build_prompt, parse_stream_line
from maxd.providers.claude_cli.parse import ReplyStream, format_cli_version, parse_cli_version

_SESSION = "3e871695-6bdc-47d1-853c-58d95d3dffd3"


def _line(payload: Mapping[str, object]) -> str:
    return json.dumps({**payload, "session_id": _SESSION}) + "\n"


def _delta(text: str, parent: str | None) -> str:
    return _line(
        {
            "type": "stream_event",
            "event": {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": text},
            },
            "parent_tool_use_id": parent,
        }
    )


def test_top_level_text_deltas_become_text_events() -> None:
    assert parse_stream_line(_delta("Merhaba!", None)) == [TextDelta(text="Merhaba!")]
    assert parse_stream_line(_delta("inside a tool", "toolu_1")) == []


@pytest.mark.parametrize("with_starts", [False, True])
def test_reply_boundaries_use_message_starts_before_tool_position(with_starts: bool) -> None:
    stream = ReplyStream()
    start = _line(
        {
            "type": "stream_event",
            "event": {"type": "message_start", "message": {"id": "turn-1"}},
        }
    )
    if with_starts:
        assert stream.parse(start) == []
    assert stream.parse(_delta("First.", None)) == [TextDelta("First.")]
    assert stream.parse(
        _line(
            {
                "type": "assistant",
                "message": {"content": [{"type": "tool_use", "id": "t1", "name": "mcp__max__x"}]},
            }
        )
    ) == [ToolCall("t1", "x")]
    if with_starts:
        # Another event for the same message is not a new turn.
        assert stream.parse(start) == []
        assert stream.parse(_delta(" Still the first.", None)) == [TextDelta(" Still the first.")]
        assert (
            stream.parse(
                _line(
                    {
                        "type": "stream_event",
                        "event": {"type": "message_start", "message": {"id": "turn-2"}},
                    }
                )
            )
            == []
        )
    assert stream.parse(_delta("Final ", None)) == [TextDelta("\n\nFinal ", starts_turn=True)]
    assert stream.parse(_delta("answer.", None)) == [TextDelta("answer.")]


def test_lines_without_run_events_map_to_nothing() -> None:
    payloads: tuple[Mapping[str, object], ...] = (
        {"type": "system", "subtype": "init", "tools": []},
        {"type": "system", "subtype": "status", "status": "requesting"},
        {"type": "stream_event", "event": {"type": "message_start"}},
        {
            "type": "stream_event",
            "event": {"type": "content_block_delta", "delta": {"type": "thinking_delta"}},
        },
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Merhaba!"}]}},
        {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning"}},
    )
    for payload in payloads:
        assert parse_stream_line(_line(payload)) == []
    assert parse_stream_line("\n") == []


def test_a_successful_result_reports_usage_then_done() -> None:
    result = _line(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "Merhaba!",
            "usage": {
                "input_tokens": 2,
                "cache_creation_input_tokens": 930,
                "cache_read_input_tokens": 10,
                "output_tokens": 8,
            },
            "num_turns": 3,
        }
    )
    assert parse_stream_line(result) == [
        Usage(
            input_tokens=942,
            output_tokens=8,
            fresh_input_tokens=2,
            cache_creation_tokens=930,
            cache_read_tokens=10,
            num_turns=3,
        ),
        Done(),
    ]


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "auth"), (403, "entitlement"), (429, "quota"), (529, "transient"), (404, "unavailable")],
)
def test_an_error_result_maps_the_api_status_to_a_code(status: int, code: str) -> None:
    result = _line(
        {
            "type": "result",
            "subtype": "success",
            "is_error": True,
            "api_error_status": status,
            "result": "There's an issue with the selected model (no-such-model).",
        }
    )
    assert parse_stream_line(result) == [
        Error(code=code, message="There's an issue with the selected model (no-such-model).")  # pyright: ignore[reportArgumentType] codes come from the parametrize table
    ]


def test_a_rejected_window_is_a_quota_error_with_its_reset_time() -> None:
    line = _line(
        {
            "type": "rate_limit_event",
            "rate_limit_info": {
                "status": "rejected",
                "rateLimitType": "five_hour",
                "resetsAt": 1796883000,
            },
        }
    )
    [event] = parse_stream_line(line)
    assert isinstance(event, Error)
    assert event.code == "quota"
    assert "five-hour limit is used up" in event.message
    assert "2026-" in event.message
    assert event.resets_at == 1796883000


def test_a_line_that_is_not_a_json_object_is_rejected() -> None:
    with pytest.raises(ValueError, match="not a JSON object"):
        parse_stream_line("[1, 2]")


def test_the_prompt_carries_earlier_turns_as_an_escaped_transcript() -> None:
    assert build_prompt([ChatMessage(role="user", text="selam")]) == "selam"
    prompt = build_prompt(
        [
            ChatMessage(role="user", text="adım <Ada>"),
            ChatMessage(role="assistant", text="Memnun oldum Ada."),
            ChatMessage(role="user", text="adım ne?"),
        ]
    )
    assert prompt == (
        "<conversation_history>\n"
        '<message role="user">adım &lt;Ada&gt;</message>\n'
        '<message role="assistant">Memnun oldum Ada.</message>\n'
        "</conversation_history>\n\n"
        "adım ne?"
    )
    with pytest.raises(ValueError, match="end with a user message"):
        build_prompt([ChatMessage(role="assistant", text="hi")])


def test_the_command_disables_built_in_tools_and_owner_settings() -> None:
    command = build_command(
        Path("/opt/homebrew/bin/claude"),
        Path("/data/.system-prompt-1.txt"),
        None,
        CLI_DEFAULT,
        False,
    )
    assert command[:2] == ["/opt/homebrew/bin/claude", "-p"]
    assert command[command.index("--tools") + 1] == ""
    assert "--allowedTools" not in command
    assert command[command.index("--setting-sources") + 1] == ""
    assert command[command.index("--system-prompt-file") + 1] == "/data/.system-prompt-1.txt"
    assert "--system-prompt" not in command
    assert "--strict-mcp-config" in command
    assert "--no-session-persistence" in command


def test_the_run_asks_the_cli_for_the_model_and_effort_it_was_given() -> None:
    command = build_command(
        Path("/opt/homebrew/bin/claude"),
        Path("/data/.system-prompt-1.txt"),
        None,
        ModelChoice("sonnet", "high"),
    )
    assert command[command.index("--model") + 1] == "sonnet"
    assert command[command.index("--effort") + 1] == "high"


def test_the_cli_keeps_its_own_model_and_effort_when_the_owner_left_them_alone() -> None:
    command = build_command(
        Path("/opt/homebrew/bin/claude"),
        Path("/data/.system-prompt-1.txt"),
        None,
        CLI_DEFAULT,
    )
    assert "--model" not in command
    assert "--effort" not in command


def test_only_top_level_assistant_tool_blocks_are_exposed() -> None:
    message = {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "text", "text": "Already emitted as a delta."},
                {
                    "type": "tool_use",
                    "id": "tool-1",
                    "name": "mcp__max__browser_navigate",
                    "input": {"url": "http://127.0.0.1:8123/"},
                },
            ]
        },
    }
    assert parse_stream_line(json.dumps(message)) == [
        ToolCall("tool-1", "browser_navigate", '{"url": "http://127.0.0.1:8123/"}')
    ]
    nested = {**message, "parent_tool_use_id": "outer"}
    assert parse_stream_line(json.dumps(nested)) == []


def test_a_tool_search_lookup_is_not_an_owner_facing_step() -> None:
    # Task 343: ToolSearch only loads a deferred definition into the model's
    # context. Emitting it would also break the activity feed, which has no
    # action kind for it, and the eval harness scores the first real call.
    message = {
        "type": "assistant",
        "message": {
            "content": [
                {
                    "type": "tool_use",
                    "id": "tool-1",
                    "name": "ToolSearch",
                    "input": {"query": "select:mcp__max__schedule_create"},
                },
                {
                    "type": "tool_use",
                    "id": "tool-2",
                    "name": "mcp__max__schedule_create",
                    "input": {"name": "x"},
                },
            ]
        },
    }
    assert parse_stream_line(json.dumps(message)) == [
        ToolCall("tool-2", "schedule_create", '{"name": "x"}')
    ]


def test_a_tool_search_result_never_reaches_the_tool_digest() -> None:
    # Task 338 on top of 343: the ToolSearch result is a deferred tool
    # definition, not a fact a tool found; ReplyStream drops it with its call.
    from maxd.providers.claude_cli.parse import ReplyStream

    stream = ReplyStream()
    call: dict[str, object] = {
        "type": "assistant",
        "message": {
            "id": "m1",
            "content": [
                {"type": "tool_use", "id": "tool-1", "name": "ToolSearch", "input": {}},
                {"type": "tool_use", "id": "tool-2", "name": "mcp__max__note_read", "input": {}},
            ],
        },
    }
    result: dict[str, object] = {
        "type": "user",
        "message": {
            "content": [
                {"type": "tool_result", "tool_use_id": "tool-1", "content": "definition text"},
                {"type": "tool_result", "tool_use_id": "tool-2", "content": "the note"},
            ]
        },
    }
    assert stream.parse(json.dumps(call)) == [ToolCall("tool-2", "note_read", "{}")]
    assert stream.parse(json.dumps(result)) == [ToolResult("tool-2", "the note")]


def test_local_mcp_config_allows_only_max_and_uses_an_environment_reference() -> None:
    url = "http://127.0.0.1:8770/mcp"
    command = build_command(
        Path("/opt/homebrew/bin/claude"),
        Path("/data/.system-prompt-1.txt"),
        url,
        CLI_DEFAULT,
        False,
    )
    # ToolSearch rides along so rarely used MCP definitions stay deferred
    # (task 343); leaving it out of --tools would load them all upfront.
    assert command[command.index("--allowedTools") + 1] == "mcp__max__*,ToolSearch"
    assert command[command.index("--tools") + 1] == "ToolSearch"
    assert command.count("--strict-mcp-config") == 1
    assert json.loads(command[command.index("--mcp-config") + 1]) == {
        "mcpServers": {
            "max": {
                "type": "http",
                "url": url,
                "timeout": 720_000,
                "headers": {"Authorization": "Bearer ${MAX_LOCAL_MCP_TOKEN}"},
            }
        }
    }


@pytest.mark.parametrize("mcp_url", [None, "http://127.0.0.1:8770/mcp"])
def test_the_clis_own_web_search_is_never_offered(mcp_url: str | None) -> None:
    """Task 351: the CLI's WebSearch ran outside Max's gate, so the conversation was
    tainted only when the stream was parsed, after the model had read the results.
    Search is Max's own ``web_search`` tool now; the built-in is only ever denied."""
    command = build_command(
        Path("/opt/homebrew/bin/claude"),
        Path("/data/.system-prompt-1.txt"),
        mcp_url,
        CLI_DEFAULT,
        False,
    )
    offered = command[command.index("--tools") + 1].split(",")
    assert "WebSearch" not in offered
    assert offered == (["ToolSearch"] if mcp_url else [""])
    if mcp_url is not None:
        allowed = command[command.index("--allowedTools") + 1].split(",")
        assert allowed == ["mcp__max__*", "ToolSearch"]
    denied_at = command.index("--disallowedTools") + 1
    assert not any("WebSearch" in part for at, part in enumerate(command) if at != denied_at)


def test_a_recorded_cli_web_search_is_never_taken_for_max_web_search() -> None:
    """A real ``claude -p --tools WebSearch`` run (CLI 2.1.337): the search is a top-level
    ``tool_use`` named ``WebSearch`` and its results come back as a ``user`` tool result.
    Max no longer offers it (task 351); should a CLI ever run it anyway, the call is
    dropped like any tool Max never offered (review 529 r1), so it is never recorded as
    Max's gated ``web_search``."""
    recording = Path(__file__).parent / "fixtures" / "claude_web_search.jsonl"
    stream = ReplyStream()
    lines = recording.read_text(encoding="utf-8").splitlines()
    events = [event for line in lines for event in stream.parse(line)]
    assert not any(isinstance(event, ToolCall) for event in events)
    # Task 338: the search result still echoes back as an internal ToolResult.
    result = events[0]
    assert isinstance(result, ToolResult)
    assert result.id == "toolu_01QjkbFazDiFpmiyL7zQMvG3"
    assert "Ankara" in result.text
    assert not result.is_error
    deltas = [event for event in events[1:-2] if isinstance(event, TextDelta)]
    assert len(deltas) == len(events) - 3
    assert not any(delta.starts_turn for delta in deltas)
    text = "".join(delta.text for delta in deltas)
    assert text.startswith("I couldn't find a reliable forecast for Ankara")
    assert "[timeanddate.com Ankara](https://www.timeanddate.com/weather/turkey/ankara)" in text
    assert events[-2:] == [
        Usage(
            input_tokens=5005,
            output_tokens=300,
            fresh_input_tokens=4,
            cache_read_tokens=1912,
            cache_creation_tokens=3089,
            num_turns=2,
        ),
        Done(ttft_ms=1404),
    ]


def _fixture_events(name: str) -> list[object]:
    """Every event a fixture recording yields through one ``ReplyStream``."""
    recording = Path(__file__).parent / "fixtures" / name
    stream = ReplyStream()
    lines = recording.read_text(encoding="utf-8").splitlines()
    return [event for line in lines for event in stream.parse(line)]


def _reply_text(events: list[object]) -> str:
    return "".join(event.text for event in events if isinstance(event, TextDelta))


@pytest.mark.parametrize(
    ("name", "usage"),
    [
        ("claude_broken_stream_retry.jsonl", Usage(8, 5, fresh_input_tokens=8)),
        ("claude_broken_stream_repeat.jsonl", Usage(9, 6, fresh_input_tokens=9)),
        ("claude_broken_stream_no_deltas.jsonl", Usage(10, 7, fresh_input_tokens=10)),
    ],
)
def test_a_broken_stream_yields_exactly_one_complete_reply(name: str, usage: Usage) -> None:
    """The three broken-stream cases, as synthetic fixtures (no ``claude`` on this VM to
    record a real retry from; each file says so in its init line).

    - retry: the stream breaks mid-word, the CLI retries, the fragment and the full
      answer would otherwise become two replies.
    - repeat: the whole answer streams twice, which would otherwise double the reply.
    - no-deltas: one whole message arrives with no streamed deltas, which would
      otherwise leave an empty reply.
    """
    events = _fixture_events(name)
    assert _reply_text(events) == "The weekly notes are ready."
    assert not any(event.starts_turn for event in events if isinstance(event, TextDelta))
    assert events[-2:] == [usage, Done()]


@pytest.mark.parametrize(
    ("output", "version", "formatted"),
    [
        ("2.1.337 (Claude Code)", (2, 1, 337), "2.1.337"),
        ("1.0.48", (1, 0, 48), "1.0.48"),
        ("Claude Code 2.1.337\n", (2, 1, 337), "2.1.337"),
    ],
)
def test_cli_version_parsing_reads_the_first_dotted_triple(
    output: str, version: tuple[int, int, int], formatted: str
) -> None:
    assert parse_cli_version(output) == version
    assert format_cli_version(version) == formatted


def test_cli_version_parsing_rejects_output_without_a_triple() -> None:
    assert parse_cli_version("not a version") is None
    assert parse_cli_version("") is None


def test_tool_result_blocks_become_internal_tool_results() -> None:
    """Task 338: a tool result the CLI echoes back is parsed, not dropped,
    so its fact can be stored with the reply as a digest."""
    line = _line(
        {
            "type": "user",
            "parent_tool_use_id": None,
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "tool-1",
                        "content": [{"type": "text", "text": "gate code 4815"}],
                    },
                    {
                        "type": "tool_result",
                        "tool_use_id": "tool-2",
                        "content": "connection refused",
                        "is_error": True,
                    },
                ],
            },
        }
    )
    assert parse_stream_line(line) == [
        ToolResult("tool-1", "gate code 4815"),
        ToolResult("tool-2", "connection refused", True),
    ]
    inside = _line(
        {
            "type": "user",
            "parent_tool_use_id": "tool-0",
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "tool-1", "content": "x"}],
            },
        }
    )
    assert parse_stream_line(inside) == []
