"""Task 539: the stored run title/outcome and sub-agent step grouping."""

import json

from maxd.providers.base import ToolCall
from maxd.providers.claude_cli.parse import ReplyStream
from maxd.run_summary import build_run_summary
from maxd.tool_steps import ToolStepEvent, group_steps


def test_summary_names_the_run_by_its_prompt_and_reply() -> None:
    summary = build_run_summary(
        "YouTube'da arama yap\nve ilk sonucu aç",
        "Aramayı yaptım ve ilk videoyu açtım. Başka bir şey ister misin?\n\nDetaylar burada.",
        None,
    )
    assert summary.title == "YouTube'da arama yap"
    assert summary.outcome == "Aramayı yaptım ve ilk videoyu açtım."
    assert summary.narrative == ("Aramayı yaptım ve ilk videoyu açtım. Başka bir şey ister misin?")


def test_summary_of_a_failed_run_carries_the_error() -> None:
    summary = build_run_summary("do the thing", "", "provider is down. retry later")
    assert summary.title == "do the thing"
    assert summary.outcome == "provider is down."
    assert summary.narrative == "provider is down."


def test_summary_without_text_stays_none() -> None:
    summary = build_run_summary(None, "", None)
    assert summary.title is None
    assert summary.outcome is None
    assert summary.narrative is None


def _step(call_id: str, agent: int) -> ToolStepEvent:
    return ToolStepEvent(
        call_id=call_id,
        kind="web_search",
        tool="web_search",
        target=None,
        outcome="unknown",
        reason=None,
        started_at="2026-12-14T00:00:00+00:00",
        duration_ms=None,
        agent=agent,
        depth=1 if agent else 0,
    )


def test_steps_group_main_then_subagents_in_start_order() -> None:
    steps = [_step("a", 0), _step("b", 1), _step("c", 0), _step("d", 2), _step("e", 1)]
    groups = group_steps(steps)
    assert [agent for agent, _ in groups] == [0, 1, 2]
    assert [step.call_id for step in groups[0][1]] == ["a", "c"]
    assert [step.call_id for step in groups[1][1]] == ["b", "e"]


def _assistant(parent: str | None, blocks: list[dict[str, object]]) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "parent_tool_use_id": parent,
            "message": {"id": "m1", "content": blocks},
        }
    )


def test_recorded_stream_with_one_subagent_numbers_its_calls() -> None:
    """A recorded CLI stream: main starts a Task, the sub-agent searches.

    The start is Max's one ``subagent`` call (task 547) and its prompt never
    rides in the events; the sub-agent's call carries its number and, like the
    main agent's calls, its arguments; its text never joins the reply.
    """
    stream = ReplyStream()
    started = stream.parse(
        _assistant(
            None,
            [
                {
                    "type": "tool_use",
                    "id": "task-1",
                    "name": "Task",
                    "input": {"prompt": "secret instructions"},
                }
            ],
        )
    )
    assert started == [ToolCall("task-1", "subagent")]
    searched = stream.parse(
        _assistant(
            "task-1",
            [
                {"type": "text", "text": "sub-agent thinking"},
                {
                    "type": "tool_use",
                    "id": "search-1",
                    "name": "mcp__max__web_search",
                    "input": {"query": "private query"},
                },
            ],
        )
    )
    assert searched == [
        ToolCall("search-1", "web_search", '{"query": "private query"}', agent=1, depth=1)
    ]
    # A parent no Task call started is still dropped whole.
    assert stream.parse(_assistant("other", [{"type": "text", "text": "x"}])) == []
