"""Capture Claude adapter payloads without invoking the real provider."""

import asyncio
import json
import sys
from pathlib import Path
from typing import cast

import pytest

from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, Done, McpConnection, Usage
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.providers.user_input import skill_user_input

_LITERAL_HEADER = "User message (literal text):\n"
_HISTORY = [
    ChatMessage("user", "Earlier question"),
    ChatMessage("assistant", "Earlier reply"),
]
_HISTORY_FRAME = (
    '<conversation_history>\n<message role="user">Earlier question</message>\n'
    '<message role="assistant">Earlier reply</message>\n</conversation_history>\n\n'
)
_SYSTEM_PROMPT = "System prompt fixture."
_MCP = McpConnection("http://127.0.0.1:8770/mcp", "fixture-token", sub_agents=True)


def _capture(tmp_path: Path, messages: list[ChatMessage]) -> tuple[str, list[str], str]:
    record = tmp_path / "record.json"
    executable = tmp_path / "fake-claude"
    executable.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "from pathlib import Path\n"
        "argv = sys.argv[1:]\n"
        "if argv == ['--version']:\n"
        "    print('2.1.337 (Claude Code)')\n"
        "    sys.exit(0)\n"
        "prompt_file = Path(argv[argv.index('--system-prompt-file') + 1])\n"
        f"Path({str(record)!r}).write_text(json.dumps({{\n"
        "    'argv': argv,\n"
        "    'system': prompt_file.read_text(encoding='utf-8'),\n"
        "    'stdin': sys.stdin.buffer.read().decode('utf-8'),\n"
        "}), encoding='utf-8')\n"
        "print(json.dumps({'type': 'result', 'is_error': False, 'usage': {}}))\n",
        encoding="utf-8",
    )
    executable.chmod(0o700)

    async def collect() -> None:
        # A fresh adapter, as when dispatching recovered queued input. The CLI
        # has no persistent session; any prior turns are passed in messages.
        provider = ClaudeSubscriptionProvider(executable, tmp_path)
        assert [
            event async for event in provider.stream(messages, _SYSTEM_PROMPT, _MCP, CLI_DEFAULT)
        ] == [
            Usage(0, 0),
            Done(),
        ]

    asyncio.run(collect())
    seen = cast(dict[str, object], json.loads(record.read_text(encoding="utf-8")))
    return cast(str, seen["stdin"]), cast(list[str], seen["argv"]), cast(str, seen["system"])


def _assert_existing_tool_boundary(argv: list[str], system: str, user_text: str) -> None:
    assert system == _SYSTEM_PROMPT
    assert all(user_text not in argument for argument in argv)
    assert "--no-session-persistence" in argv
    assert "--resume" not in argv and "--continue" not in argv
    assert "--strict-mcp-config" in argv
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert argv[argv.index("--tools") + 1] == "ToolSearch,Agent"
    assert argv[argv.index("--allowedTools") + 1] == "mcp__max__*,ToolSearch,Agent"
    denied = argv[argv.index("--disallowedTools") + 1].split(",")
    assert denied[:2] == ["WebSearch", "WebFetch"]


@pytest.mark.parametrize(
    ("text", "history", "expected_prefix"),
    [
        ("/fixture Find a glossary entry.", [], _LITERAL_HEADER),
        (" \t\r\n/fixture Prose with a leading slash.", [], _LITERAL_HEADER),
        ("\ufeff \n\ufeff\t/fixture Queued literal text.", [], _LITERAL_HEADER),
        ("/fixture Literal text after reconnect.", _HISTORY, _HISTORY_FRAME),
        ("Ordinary prose mentioning /fixture.", [], ""),
        ("Ordinary prose after reconnect.", _HISTORY, _HISTORY_FRAME),
    ],
)
def test_user_input_at_final_cli_boundary(
    tmp_path: Path, text: str, history: list[ChatMessage], expected_prefix: str
) -> None:
    """Task 236: the CLI needs a non-command prefix even when there is no transcript."""
    payload, argv, system = _capture(tmp_path, [*history, ChatMessage("user", text)])
    assert payload == expected_prefix + text
    assert not payload.lstrip().lstrip("\ufeff").lstrip().startswith("/")
    _assert_existing_tool_boundary(argv, system, text)


def test_approved_skill_text_travels_as_one_user_turn(tmp_path: Path) -> None:
    """Task 236: no skills text goes into CLI arguments, system prompt, or history."""
    instructions = '/fixture Summarize the notes.\nUse "one line" for café items.'
    words = "/literal Keep <today> separate."
    message = skill_user_input(instructions, words)
    payload, argv, system = _capture(tmp_path, [*_HISTORY, ChatMessage("user", message)])
    head = _HISTORY_FRAME + "Owner-approved skill input:\n"
    assert payload.startswith(head)
    assert json.loads(payload.removeprefix(head)) == {
        "skill_instructions": instructions,
        "user_text": words,
    }
    _assert_existing_tool_boundary(argv, system, instructions)
    assert all(words not in argument for argument in argv)
