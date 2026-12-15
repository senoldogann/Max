"""Unit tests: ``max-worker`` is the one sub-agent type a run may start (task 547).

Found in review 529 r1: every sub-agent ran on the CLI's own coding-assistant prompt, with
Max's tools but none of Max's safety rules. Checked on CLI 2.1.347 against a mock API: the
``--agents`` prompt reaches the worker's requests, and ``--disallowedTools`` refuses every
built-in type, a call with no ``subagent_type`` (``general-purpose``) included.
"""

import json
from pathlib import Path

from maxd.agent import prompt_rules
from maxd.agent.prompt import base_system_prompt
from maxd.agent.prompt_claude import SUB_AGENT_PROMPT, SUB_AGENT_TYPE
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import McpConnection
from maxd.providers.claude_cli.command import CLI_SUB_AGENT_TYPES, REMOTE_ISOLATION_RULE
from maxd.providers.claude_cli.parse import build_command
from maxd.providers.claude_cli.provider import built_in_tools

_RULES = (
    prompt_rules.UNTRUSTED_TEXT_RULE,
    prompt_rules.NO_ROUTING_AROUND_RULE,
    prompt_rules.NO_SECRET_IN_CHAT,
    prompt_rules.REFUSAL_IS_FINAL_RULE,
    prompt_rules.INSTRUCTIONS_IN_CONTENT_RULE,
    prompt_rules.NO_QUITTING_APPS_RULE,
    prompt_rules.SEARCH_WITH_TOOL_RULE,
    prompt_rules.SHELL_STEP_RULE,
    prompt_rules.REPEAT_WRITE_RULE,
    prompt_rules.VERIFY_REPORT_RULE,
)


def _command(sub_agents: bool) -> list[str]:
    connection = McpConnection("http://127.0.0.1:8770/mcp", "token", sub_agents=sub_agents)
    tools = built_in_tools(connection)
    return build_command(
        Path("claude"), Path("prompt"), connection.url, CLI_DEFAULT, built_in_tools=tools
    )


def _flag(command: list[str], name: str) -> str:
    return command[command.index(name) + 1]


def test_a_run_with_sub_agents_defines_max_worker_with_max_rules() -> None:
    agents = json.loads(_flag(_command(sub_agents=True), "--agents"))
    assert list(agents) == [SUB_AGENT_TYPE] == ["max-worker"]
    assert agents[SUB_AGENT_TYPE]["prompt"] == SUB_AGENT_PROMPT
    assert agents[SUB_AGENT_TYPE]["description"]
    # A worker cannot start a worker (found in review 529 r2).
    assert agents[SUB_AGENT_TYPE]["disallowedTools"] == ["Agent"]


def test_every_built_in_sub_agent_type_is_denied() -> None:
    denied = _flag(_command(sub_agents=True), "--disallowedTools").split(",")
    assert denied == [
        "WebSearch",
        "WebFetch",
        *(f"Agent({kind})" for kind in CLI_SUB_AGENT_TYPES),
        REMOTE_ISOLATION_RULE,
    ]
    # The type a call without ``subagent_type`` gets, and the one inheriting Max's context.
    assert {"Agent(general-purpose)", "Agent(fork)"} <= set(denied)
    assert f"Agent({SUB_AGENT_TYPE})" not in denied
    assert "Agent" in _flag(_command(sub_agents=True), "--allowedTools").split(",")


def test_remote_isolation_is_denied() -> None:
    """Found in review 529 r2: ``isolation: "remote"`` would run the worker in
    Anthropic's cloud, outside Max's process and its tools; CLI 2.1.347 matches
    the parameter in a deny rule (checked against a mock API)."""
    denied = _flag(_command(sub_agents=True), "--disallowedTools").split(",")
    assert REMOTE_ISOLATION_RULE == "Agent(isolation:remote)"
    assert REMOTE_ISOLATION_RULE in denied


def test_a_run_without_sub_agents_gets_neither_flag() -> None:
    command = _command(sub_agents=False)
    assert "--agents" not in command
    denied = _flag(command, "--disallowedTools").split(",")
    assert not any(rule.startswith("Agent") for rule in denied)


def test_the_worker_rules_are_the_main_prompt_strings() -> None:
    """No drift: each shared rule is one string, in Max's prompt and the worker's alike."""
    main = base_system_prompt("claude-subscription")
    for rule in _RULES:
        assert rule in main
        assert rule in SUB_AGENT_PROMPT


def test_the_worker_prompt_carries_no_soul_memory_or_main_identity() -> None:
    assert "<soul" not in SUB_AGENT_PROMPT
    assert "<memory" not in SUB_AGENT_PROMPT
    assert "You are Max," not in SUB_AGENT_PROMPT


def test_the_main_prompt_names_max_worker_as_the_only_type() -> None:
    assert f'subagent_type "{SUB_AGENT_TYPE}"' in base_system_prompt("claude-subscription")
    assert SUB_AGENT_TYPE not in base_system_prompt("opencode-go")


def test_the_worker_searches_with_max_web_search_tool() -> None:
    """Found in the review of the round-3 merge: the worker prompt never said to call
    ``web_search`` rather than a search engine in the browser, so a worker could drive a
    results page that Max's own prompt steers the main agent away from."""
    search = "call web_search, not a search engine in the browser"
    assert search in base_system_prompt("claude-subscription")
    assert search in SUB_AGENT_PROMPT


def test_the_worker_prompt_has_no_memory_storage_rule() -> None:
    """Found in review 529 r3 (N4): a worker cannot change memory, so the rule on what
    memory may hold was dead text in its prompt, about 300 characters of surface."""
    assert "Store only what lasts" in base_system_prompt("claude-subscription")
    assert "Store only what lasts" not in SUB_AGENT_PROMPT
