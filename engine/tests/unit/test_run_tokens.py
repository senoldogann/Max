import asyncio
from hashlib import sha256
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.api.run_launch import RunToolAccess


def test_run_tokens_are_single_run_and_revocable() -> None:
    tokens = RunTokens()
    one = RunContext("one", "full_auto", None, "fixture-chat", ConversationTaint(False))
    two = RunContext("two", "ask_risky", "schedule", "fixture-chat", ConversationTaint(False))
    first = tokens.mint(one)
    second = tokens.mint(two)
    assert first != second and len(first) == len(second) == 43
    assert tokens.resolve(first) == one
    assert tokens.resolve(second) == two
    assert tokens.resolve(sha256(first.encode()).hexdigest()) is None
    assert tokens.resolve(first + " ") is None
    assert tokens.resolve("未授权") is None
    tokens.revoke(first)
    assert tokens.resolve(first) is None
    assert tokens.resolve(second) == two
    tokens.revoke(first)


def test_cancelled_run_lease_is_revoked(tmp_path: Path) -> None:
    async def scenario() -> None:
        tokens = RunTokens()
        access = RunToolAccess(
            "http://127.0.0.1:8770/mcp",
            tokens,
        )
        run = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
        ready: asyncio.Queue[str] = asyncio.Queue()

        async def running() -> None:
            with access.lease(run) as connection:
                await ready.put(connection.token)
                await asyncio.Event().wait()

        task = asyncio.create_task(running())
        token = await ready.get()
        assert tokens.resolve(token) == run
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert tokens.resolve(token) is None

    asyncio.run(scenario())
