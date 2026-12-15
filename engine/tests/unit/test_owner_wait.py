"""Task 597: a held run waits instead of acting, asking or ending.

The owner asked (2026-12-14) that taking control of the live view pause
the run until hand-back; t3's design review (msg 4943) put one outer
wait in ``dispatch_tool`` with the inner guards instant, a slice counted
from the call's start, an ``ended`` board state, a paused watchdog and
a 60-minute hold ceiling. These tests run that wait on the virtual
clock with fake handlers; the real-browser wiring is
``tests/integration/test_owner_control.py``.
"""

import asyncio
import json

import httpx

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.dispatch import WAIT_SLICE_SECONDS, dispatch_tool
from maxd.agent.tools.owner_control import owner_step_refusal
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api import go_run
from maxd.live.handoff import OWNER_REFUSAL, OwnerControl
from maxd.providers.base import ChatMessage, Done, ProviderPrompt
from maxd.providers.claude_cli.names import MCP_WAIT_MS
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.secrets import Secrets
from support.virtual_clock import LoopTime, run_on_virtual_clock

RUN = RunContext("run-1", "full_auto", None, "chat-1", ConversationTaint(False))
OTHER = RunContext("run-2", "full_auto", None, "chat-2", ConversationTaint(False))


def _board() -> OwnerControl:
    return OwnerControl(clock=LoopTime.monotonic)


def _registry(calls: list[str], *names: str) -> ToolRegistry:
    def handler_for(name: str):
        async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
            calls.append(name)
            return ToolResult(f"{name} ran", False)

        return handler

    return ToolRegistry(tuple((ToolSpec(name, name, {}), handler_for(name)) for name in names))


def test_every_tool_of_a_held_run_waits_and_page_changing_looks_first() -> None:
    """Task 597: shell, ask and look wait too; only page-changing is skipped."""

    async def main() -> None:
        for name, runs_after in (
            ("browser_act", False),
            ("browser_action_run", False),
            ("fill_secret", False),
            ("shell_run", True),
            ("ask_owner", True),
            ("browser_look", True),
            ("web_fetch", True),
        ):
            control = _board()
            calls: list[str] = []
            control.take_over(RUN.run_id, "phone")
            task = asyncio.create_task(
                dispatch_tool(RUN, _registry(calls, name), name, {}, control)
            )
            await asyncio.sleep(5)
            assert not task.done() and calls == [], name
            control.hand_back(RUN.run_id, "phone")
            result = await task
            if runs_after:
                assert not result.is_error and calls == [name], (name, result.text)
            else:
                assert result.is_error and "view_before_release" in result.text, name
                assert "Look first" in result.text and calls == [], name

    run_on_virtual_clock(main())


def test_the_slice_is_under_the_cli_timeout_and_expires_from_the_call_start() -> None:
    """Task 597 review: the slice derives from MCP_WAIT_MS with a margin."""

    async def main() -> None:
        assert WAIT_SLICE_SECONDS < MCP_WAIT_MS / 1000
        control = _board()
        calls: list[str] = []
        control.take_over(RUN.run_id, "phone")
        result = await dispatch_tool(
            RUN, _registry(calls, "browser_act"), "browser_act", {}, control
        )
        assert result.text == OWNER_REFUSAL
        assert "Repeat the call; do not answer, ask or finish" in result.text
        assert calls == []
        assert asyncio.get_running_loop().time() == WAIT_SLICE_SECONDS

    run_on_virtual_clock(main())


def test_a_refusal_after_a_long_approval_waits_only_the_rest_of_the_slice() -> None:
    """Task 597 review: an approval may already have taken 600 s of the call."""

    async def main() -> None:
        control = _board()

        async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
            await asyncio.sleep(500)  # the approval card
            control.take_over(run.run_id, "phone")
            return ToolResult(OWNER_REFUSAL, True, refusal=owner_step_refusal("browser_act"))

        registry = ToolRegistry(((ToolSpec("browser_act", "act", {}), handler),))
        result = await dispatch_tool(RUN, registry, "browser_act", {}, control)
        assert result.text == OWNER_REFUSAL
        # 500 s of approval + 100 s of wait: the slice ends at 600, not 1100.
        assert asyncio.get_running_loop().time() == WAIT_SLICE_SECONDS

    run_on_virtual_clock(main())


def test_a_mid_dispatch_refusal_waits_then_looks_first() -> None:
    """Task 597 review: live(), post-approval and fill_secret refusals wait."""

    async def main() -> None:
        for name, refusal_text, typed in (
            ("browser_act", "This run has ended. The action was not taken.", True),
            (
                "fill_secret",
                "error [owner_has_control]: The owner has taken control of this "
                "run's live view, so the saved login was not filled.",
                False,
            ),
        ):
            control = _board()
            calls: list[str] = []

            async def handler(
                run: RunContext,
                arguments: JsonObject,
                name: str = name,
                calls: list[str] = calls,
                control: OwnerControl = control,
                refusal_text: str = refusal_text,
                typed: bool = typed,
            ) -> ToolResult:
                calls.append(name)
                control.take_over(run.run_id, "phone")
                return ToolResult(
                    refusal_text,
                    True,
                    refusal=owner_step_refusal(name) if typed else None,
                )

            registry = ToolRegistry(((ToolSpec(name, name, {}), handler),))
            task = asyncio.create_task(dispatch_tool(RUN, registry, name, {}, control))
            await asyncio.sleep(5)
            assert not task.done() and calls == [name], name
            control.hand_back(RUN.run_id, "phone")
            result = await task
            assert "view_before_release" in result.text and calls == [name], name

    run_on_virtual_clock(main())


def test_a_replay_refusal_stops_cleanly_then_waits_for_the_hand_back() -> None:
    """Task 597 review: inner guards instant, but the result waits (review)."""

    async def main() -> None:
        control = _board()

        async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
            control.take_over(run.run_id, "phone")
            return ToolResult("Replay stopped after a control handoff.", True)

        registry = ToolRegistry(((ToolSpec("browser_action_run", "run", {}), handler),))
        task = asyncio.create_task(dispatch_tool(RUN, registry, "browser_action_run", {}, control))
        await asyncio.sleep(5)
        assert not task.done()  # stopped, but not returned to the model held
        control.hand_back(RUN.run_id, "phone")
        result = await task
        assert "view_before_release" in result.text

    run_on_virtual_clock(main())


def test_a_call_in_flight_at_take_over_returns_only_after_hand_back() -> None:
    """Task 597 review: a success, a denial and a read all wait to return."""

    async def main() -> None:
        for name, outcome in (
            ("browser_act", ToolResult("acted", False)),
            ("shell_run", ToolResult("denied by the owner", True)),
            ("browser_look", ToolResult("the page", False)),
        ):
            control = _board()

            async def handler(
                run: RunContext,
                arguments: JsonObject,
                control: OwnerControl = control,
                outcome: ToolResult = outcome,
            ) -> ToolResult:
                control.take_over(run.run_id, "phone")
                return outcome

            registry = ToolRegistry(((ToolSpec(name, name, {}), handler),))
            task = asyncio.create_task(dispatch_tool(RUN, registry, name, {}, control))
            await asyncio.sleep(5)
            assert not task.done(), name
            control.hand_back(RUN.run_id, "phone")
            result = await task
            assert result.text == outcome.text, name

    run_on_virtual_clock(main())


def test_a_dropped_connection_wakes_the_waiter() -> None:
    """Task 597: hand_back_all (connection close) wakes like a hand-back."""

    async def main() -> None:
        control = _board()
        calls: list[str] = []
        control.take_over(RUN.run_id, "phone")
        task = asyncio.create_task(
            dispatch_tool(RUN, _registry(calls, "browser_look"), "browser_look", {}, control)
        )
        await asyncio.sleep(5)
        assert not task.done()
        control.hand_back_all("phone")
        result = await task
        assert not result.is_error and calls == ["browser_look"]

    run_on_virtual_clock(main())


def test_stop_and_shutdown_free_waiters_and_never_run_the_tool() -> None:
    """Task 597 review: ended is checked first; forget and close wake waiters."""

    async def main() -> None:
        control = _board()
        calls: list[str] = []
        control.take_over(RUN.run_id, "phone")
        control.take_over(OTHER.run_id, "phone")
        stopped = asyncio.create_task(
            dispatch_tool(RUN, _registry(calls, "browser_act"), "browser_act", {}, control)
        )
        shut_down = asyncio.create_task(
            dispatch_tool(OTHER, _registry(calls, "shell_run"), "shell_run", {}, control)
        )
        await asyncio.sleep(5)
        control.forget(RUN.run_id)  # the stop path's close_run
        result = await stopped
        assert result.is_error and result.text.startswith("This run has ended")
        control.hand_back(RUN.run_id, "phone")  # never reads as a hand-back
        again = await dispatch_tool(
            RUN, _registry(calls, "browser_look"), "browser_look", {}, control
        )
        assert again.text.startswith("This run has ended")
        control.close()  # shutdown
        result = await shut_down
        assert result.is_error and result.text.startswith("This run has ended")
        assert calls == []

    run_on_virtual_clock(main())


def test_two_connections_and_take_back_take_resolve_on_the_state() -> None:
    """Task 597 review: multi-connection holds and take-back-take races."""

    async def main() -> None:
        control = _board()
        calls: list[str] = []
        control.take_over(RUN.run_id, "phone")
        control.take_over(RUN.run_id, "mac")
        task = asyncio.create_task(
            dispatch_tool(RUN, _registry(calls, "browser_act"), "browser_act", {}, control)
        )
        await asyncio.sleep(5)
        control.hand_back(RUN.run_id, "phone")
        await asyncio.sleep(5)
        assert not task.done()  # the Mac still holds it
        # Hand back and take again before the waiter can resume.
        control.hand_back(RUN.run_id, "mac")
        control.take_over(RUN.run_id, "phone")
        await asyncio.sleep(5)
        assert not task.done() and calls == []
        control.hand_back(RUN.run_id, "phone")
        result = await task
        assert "view_before_release" in result.text and calls == []

    run_on_virtual_clock(main())


def test_extension_tools_wait_for_another_runs_hold() -> None:
    """Task 597 review: cross-run extension scope; desktop_act is the limit."""

    async def main() -> None:
        control = _board()
        calls: list[str] = []
        control.take_over(RUN.run_id, "phone")
        registry = _registry(calls, "browser_extension_load", "desktop_act")
        task = asyncio.create_task(
            dispatch_tool(OTHER, registry, "browser_extension_load", {}, control)
        )
        await asyncio.sleep(5)
        assert not task.done() and calls == []
        # Another run's desktop_act is not held back (documented limit).
        desktop = await dispatch_tool(OTHER, registry, "desktop_act", {}, control)
        assert not desktop.is_error and calls == ["desktop_act"]
        control.hand_back(RUN.run_id, "phone")
        result = await task
        assert not result.is_error and calls == ["desktop_act", "browser_extension_load"]

    run_on_virtual_clock(main())


def test_the_go_path_waits_out_a_hold() -> None:
    """Task 597 review: the Go route shares the dispatch wait."""

    async def main() -> None:
        control = OwnerControl()
        calls: list[str] = []
        url = "https://example.test/garden"
        replies = [
            {
                "choices": [
                    {
                        "index": 0,
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "type": "function",
                                    "id": "read-0",
                                    "function": {
                                        "name": "web_fetch",
                                        "arguments": json.dumps({"url": url, "mode": "text"}),
                                    },
                                }
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            },
            {"choices": [{"index": 0, "delta": {"content": "Iris"}, "finish_reason": "stop"}]},
        ]

        def intercept(request: httpx.Request) -> httpx.Response:
            chunk = json.dumps(replies.pop(0))
            return httpx.Response(200, text=f"data: {chunk}\n\ndata: [DONE]\n\n")

        async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
            calls.append("web_fetch")
            return ToolResult("<web_content>Garden: iris</web_content>", False)

        registry = ToolRegistry(
            (
                (
                    ToolSpec(
                        "web_fetch",
                        "Read public text.",
                        {},
                        lambda args: args == {"url": url, "mode": "text"},
                    ),
                    handler,
                ),
            )
        )
        access = go_run.GoToolAccess()
        tools = go_run.GoTools(access, registry, control)
        run = RunContext("go-run", "ask_risky", None, "go-chat", ConversationTaint(False))
        prompt = ProviderPrompt([ChatMessage("user", "What grows?")], "Read public text.")
        control.take_over(run.run_id, "phone")
        async with httpx.AsyncClient(transport=httpx.MockTransport(intercept)) as client:
            provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-key"}, None), "fake", ()
            )
            with access.lease(run):

                async def collect() -> list[object]:
                    return [item async for item in tools.stream(provider, prompt, run)]

                task = asyncio.create_task(collect())
                await asyncio.sleep(0.05)
                assert not task.done() and calls == []
                control.hand_back(run.run_id, "phone")
                events = await asyncio.wait_for(task, 5)
        assert calls == ["web_fetch"]
        assert isinstance(events[-1], Done)

    asyncio.run(main())
