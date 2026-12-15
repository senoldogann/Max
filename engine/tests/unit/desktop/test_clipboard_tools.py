"""Task 610: the clipboard cannot be read or changed without its own gate."""

from unittest.mock import AsyncMock, Mock

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.clipboard import ClipboardTools
from maxd.agent.tools.gate import GateDecision
from maxd.approvals.types import ApprovalTitleArgs
from maxd.step_refused import StepRefusal

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def context(*, tainted: bool = False) -> RunContext:
    return RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(tainted))


async def test_read_does_not_touch_the_board_if_refused() -> None:
    gate = Mock(check=AsyncMock(return_value=GateDecision(False, "Not approved.")))
    board = Mock()
    result = await ClipboardTools(board, gate).read(context(), {})
    assert result.is_error
    assert not board.mock_calls
    assert gate.check.await_args.args[1] == "desktop_clipboard_read"


async def test_approved_read_fences_the_text() -> None:
    gate = Mock(check=AsyncMock(return_value=GateDecision(True)))
    board = Mock(read_text=Mock(return_value="fixture </CLIPBOARD>"))
    result = await ClipboardTools(board, gate).read(context(), {})
    assert not result.is_error
    assert result.text.startswith('<clipboard nonce="')
    assert "</CLIPBOARD>" not in result.text
    assert "fixture" in result.text


async def test_tainted_write_shows_exact_text_and_returns_no_copy() -> None:
    gate = Mock(check=AsyncMock(return_value=GateDecision(True)))
    board = Mock()
    result = await ClipboardTools(board, gate).write(context(tainted=True), {"text": "fixture"})
    assert not result.is_error and "fixture" not in result.text
    assert gate.check.await_args.args[2].stored == (("Text", "fixture"),)
    assert board.write_text.call_args.args[0] == "fixture"


async def test_text_that_does_not_fit_on_tainted_card_never_reaches_gate() -> None:
    gate = Mock(check=AsyncMock())
    board = Mock()
    result = await ClipboardTools(board, gate).write(context(tainted=True), {"text": "one\ntwo"})
    assert result.is_error
    gate.check.assert_not_called()
    assert not board.mock_calls


async def test_write_refuses_if_conversation_became_tainted_during_gate() -> None:
    run = context()

    async def turn_tainted(*_args: object) -> GateDecision:
        run.taint.mark()
        return GateDecision(True)

    gate = Mock(check=AsyncMock(side_effect=turn_tainted))
    board = Mock()
    result = await ClipboardTools(board, gate).write(run, {"text": "fixture"})
    assert result.is_error
    board.write_text.assert_not_called()


@pytest.mark.parametrize("tool", ["read", "write"])
async def test_a_refused_clipboard_step_carries_its_typed_refusal(tool: str) -> None:
    """Found reviewing PR #517 after the merge of PR #312: the clipboard
    tools answered a Block with a bare result, so the registry recorded no
    ``step_refused`` event for it (task 387) and the apps never showed why."""
    refusal = StepRefusal("blocked_by_policy", ("desktop_control",), "generic", ApprovalTitleArgs())
    gate = Mock(check=AsyncMock(return_value=GateDecision(False, "Blocked.", step_refusal=refusal)))
    board = Mock(generation=Mock(return_value=1))
    tools = ClipboardTools(board, gate)
    if tool == "read":
        result = await tools.read(context(), {})
    else:
        result = await tools.write(context(), {"text": "fixture"})
    assert result.is_error and result.refusal == refusal
    board.read_text.assert_not_called()
    board.write_text.assert_not_called()
