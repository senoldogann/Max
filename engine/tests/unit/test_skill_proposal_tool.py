"""Model-proposed skills are only pending and use engine-owned provenance."""

import asyncio
from collections.abc import Callable

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.propose_skill import ProposeSkill
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult

_RUN = RunContext("owner-run", "full_auto", None, "owner-chat", ConversationTaint(False))
_REQUEST: JsonObject = {
    "slug": "tidy-list",
    "title": "Tidy list",
    "instructions": "Group these items by purpose.\nKeep their exact spelling.",
}


def _call(tools: ToolRegistry, run: RunContext, args: JsonObject) -> ToolResult:
    return asyncio.run(tools.call(run, "skill_propose", args))


def test_proposal_passes_exact_arguments_without_echoing_them() -> None:
    seen: list[tuple[str, str, str, str]] = []

    def store(run_id: str, slug: str, title: str, instructions: str) -> bool:
        seen.append((run_id, slug, title, instructions))
        return True

    tools = ProposeSkill(store, eligible=lambda run: run is _RUN).registry()
    assert [spec.name for spec in tools.specs] == ["skill_propose"]
    result = _call(tools, _RUN, _REQUEST)
    assert seen == [
        (
            "owner-run",
            "tidy-list",
            "Tidy list",
            "Group these items by purpose.\nKeep their exact spelling.",
        )
    ]
    assert not result.is_error
    assert result.text == "Skill proposal queued for owner review. Nothing was saved or run."
    assert _RUN.activity.items() == ()


def _reject_run(_run: RunContext) -> bool:
    return False


@pytest.mark.parametrize("eligible", [None, _reject_run])
def test_missing_or_refused_provenance_never_writes(
    eligible: Callable[[RunContext], bool] | None,
) -> None:
    def must_not_write(*_args: str) -> bool:
        pytest.fail("unverified provenance cannot create proposals")

    tool = ProposeSkill(must_not_write, eligible=eligible)
    result = _call(tool.registry(), _RUN, _REQUEST)
    assert result.is_error
    assert result.text == "Skill proposals are not available in this run."


def test_schedule_and_model_supplied_identity_are_refused_without_writes() -> None:
    def must_not_write(*_args: str) -> bool:
        pytest.fail("incorrect identity cannot create proposals")

    tool = ProposeSkill(must_not_write, eligible=lambda _: True).registry()
    scheduled = RunContext(
        "scheduled-run", "full_auto", "schedule", "scheduled-chat", ConversationTaint(False)
    )
    assert (_call(tool, scheduled, _REQUEST)).is_error
    spoofed = {**_REQUEST, "run_id": "trusted-owner", "outside_data": False}
    result = _call(tool, _RUN, spoofed)
    assert result.is_error
    assert "trusted-owner" not in result.text


def test_store_rejection_does_not_expose_proposal_details() -> None:
    def reject(*_args: str) -> bool:
        return False

    tool = ProposeSkill(reject, eligible=lambda _: True).registry()
    result = _call(tool, _RUN, _REQUEST)
    assert result.is_error
    assert result.text == "Skill proposal could not be created."
