"""Owner help requests (task 249): raise, hand back, stop, shutdown."""

import asyncio
import logging
from typing import cast

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.owner_help import RequestOwnerHelp
from maxd.agent.tools.registry import ToolResult
from maxd.live.handoff import Holder, OwnerControl, holder, owner_refusal
from maxd.live.help import HelpBroker, HelpEvent, HelpRequested, HelpResolved
from maxd.live.remote_input import TextInput
from maxd.notify.notifier import PushNotifier
from maxd.notify.payloads import help_payload
from maxd.providers.events import event_from_dict, event_to_dict

RUN = RunContext("r1", "ask_risky", None, "c1", ConversationTaint(False))


class _Pushes:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, str]] = []

    async def help_needed(
        self, request_id: str, kind: str, run_id: str, conversation_id: str
    ) -> None:
        self.calls.append((request_id, kind, run_id, conversation_id))


def _setup() -> tuple[OwnerControl, RequestOwnerHelp, list[HelpEvent], _Pushes]:
    control = OwnerControl()
    events: list[HelpEvent] = []
    broker = HelpBroker(control, lambda run_id, event: events.append(event) or 1)
    pushes = _Pushes()
    broker.notify = cast(PushNotifier, pushes)
    return control, RequestOwnerHelp(broker), events, pushes


async def _raised(tool: RequestOwnerHelp) -> asyncio.Task[ToolResult]:
    task = asyncio.create_task(tool.call(RUN, {"kind": "captcha"}))
    await asyncio.sleep(0)
    assert not task.done()  # the run waits, paused
    return task


def test_raise_pauses_under_owner_holder_and_pushes() -> None:
    async def scenario() -> None:
        control, tool, events, pushes = _setup()
        task = await _raised(tool)
        assert holder(control.get("r1")) is Holder.OWNER
        assert owner_refusal(control.get("r1")) is not None
        (requested,) = events
        assert isinstance(requested, HelpRequested) and requested.kind == "captcha"
        assert pushes.calls == [(requested.request_id, "captcha", "r1", "c1")]
        # A second request while one waits is refused, not queued.
        again = await tool.call(RUN, {"kind": "login"})
        assert again.is_error and len(events) == 1
        control.hand_back("r1", "phone")  # Continue, without taking control first
        result = await task
        assert not result.is_error and "handed control back" in result.text
        assert holder(control.get("r1")) is Holder.AGENT
        assert isinstance(events[1], HelpResolved) and events[1].status == "continued"

    asyncio.run(scenario())


def test_hand_back_after_typing_logs_counts_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        control, tool, events, _ = _setup()
        task = await _raised(tool)
        control.take_over("r1", "phone")
        control.record_input("r1", "phone", [TextInput(kind="text", text="hunter2-secret")])
        with caplog.at_level(logging.INFO):
            control.hand_back("r1", "phone")
        assert not (await task).is_error
        assert "hunter2-secret" not in caplog.text
        assert "hunter2-secret" not in repr(events)
        # The release stales every view taken before it.
        assert control.get("r1").releases == 1

    asyncio.run(scenario())


def test_disconnect_does_not_resolve_the_wait() -> None:
    async def scenario() -> None:
        control, tool, _, _ = _setup()
        task = await _raised(tool)
        control.take_over("r1", "phone")
        control.hand_back_all("phone")  # the socket closed; not Continue
        await asyncio.sleep(0)
        assert not task.done()
        assert holder(control.get("r1")) is Holder.OWNER
        control.hand_back("r1", "mac")
        assert not (await task).is_error

    asyncio.run(scenario())


def test_stop_all_cancelling_the_wait_clears_it() -> None:
    """Stop and stop-all cancel the run task; the wait must not hang
    or leave the run under the owner-holder state."""

    async def scenario() -> None:
        control, tool, events, _ = _setup()
        task = await _raised(tool)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert holder(control.get("r1")) is Holder.AGENT
        assert isinstance(events[1], HelpResolved) and events[1].status == "stopped"

    asyncio.run(scenario())


def test_shutdown_ending_the_run_resolves_as_stopped() -> None:
    """Shutdown ends the run (``close_run`` forgets its control state);
    a waiting help request resolves instead of hanging."""

    async def scenario() -> None:
        control, tool, events, _ = _setup()
        task = await _raised(tool)
        control.forget("r1")
        result = await task
        assert result.is_error and "ended while waiting" in result.text
        assert isinstance(events[1], HelpResolved) and events[1].status == "stopped"

    asyncio.run(scenario())


def test_help_push_is_time_sensitive_and_carries_no_page_text() -> None:
    payload = help_payload("h1", "payment", "r1", "c1")
    aps = cast(dict[str, object], payload["aps"])
    assert aps["interruption-level"] == "time-sensitive"
    assert aps["category"] == "APPROVAL_OPEN"  # an existing category, no actions
    assert payload["kind"] == "owner_help" and payload["help_kind"] == "payment"
    assert payload["run_id"] == "r1" and payload["conversation_id"] == "c1"
    assert "body" not in cast(dict[str, object], aps["alert"])


def test_help_events_round_trip() -> None:
    for event in (HelpRequested("h1", "login"), HelpResolved("h1", "continued")):
        assert event_from_dict(event_to_dict(event)) == event
