import asyncio
from hashlib import sha256
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.api.run_launch import RunToolAccess
from maxd.schedules.models import ApprovalMode
from maxd.store.policy import Choice, PolicyStore, start_rule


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
            web_search=True,
            policy=PolicyStore(tmp_path / "maxd.sqlite3"),
        )
        run = RunContext(
            "fixture",
            "full_auto",
            None,
            "fixture-chat",
            ConversationTaint(False),
            start_rule=start_rule(PolicyStore(tmp_path / "maxd.sqlite3").read(), "full_auto"),
        )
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


@pytest.mark.parametrize(
    ("choice", "mode", "searches"),
    [
        ("inherit", "full_auto", True),
        ("inherit", "ask_risky", True),
        ("ask", "ask_risky", True),
        ("block", "full_auto", False),
        ("block", "ask_risky", False),
    ],
)
def test_web_browsing_block_turns_off_the_providers_web_search(
    tmp_path: Path, choice: Choice, mode: ApprovalMode, searches: bool
) -> None:
    """Task 203: Block on Web browsing also stops the CLI's built-in WebSearch.

    The run carries the start rule bound at claim (task 386); a run
    without one gets no search, whatever the policy now says.
    """
    policy = PolicyStore(tmp_path / "maxd.sqlite3")
    if choice != "inherit":
        policy.patch("web_browsing", choice, policy.read().revision)
    access = RunToolAccess("http://127.0.0.1:8770/mcp", RunTokens(), True, policy)
    run = RunContext(
        "fixture",
        mode,
        None,
        "fixture-chat",
        ConversationTaint(False),
        start_rule=start_rule(policy.read(), mode),
    )
    with access.lease(run) as connection:
        assert connection.web_search is searches
    with access.lease(
        RunContext("no-rule", mode, None, "fixture-chat", ConversationTaint(False))
    ) as connection:
        assert connection.web_search is False


def test_an_endpoint_without_web_search_never_offers_it(tmp_path: Path) -> None:
    """The memory tidy endpoint stays without search whatever the policy says."""
    access = RunToolAccess(
        "http://127.0.0.1:8770/memory-mcp",
        RunTokens(),
        web_search=False,
        policy=PolicyStore(tmp_path / "maxd.sqlite3"),
    )
    with access.lease(
        RunContext("tidy", "full_auto", None, "fixture-chat", ConversationTaint(False))
    ) as connection:
        assert connection.web_search is False
