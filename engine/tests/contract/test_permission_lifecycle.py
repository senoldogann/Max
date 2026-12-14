"""Mid-run changes, corrupt policy and taint (task 367 part 1).

On the cc201816 base (task 386), D1 and D2 are plain tests: a run in
progress takes the stricter of its start rule and the current one, so
a loosening never widens it and a narrowing applies at once, mode
included. A second device changing the policy mid-run, a PATCH racing
a gate check, a corrupt policy, taint through the real wrapper and
``memory_recall`` under Ask and Block (docs fix D3) are pinned here.
"""

import asyncio
import sqlite3
from pathlib import Path

import pytest

from contract.conftest import Page
from contract.doubles import fresh_credentials
from contract.harness import Env
from maxd.agent.tools.gate import ToolTarget
from maxd.store.policy import CATEGORIES, CategoryId, Choice, gate_result

ALL_ALLOW: dict[CategoryId, Choice] = {item: "allow" for item in CATEGORIES}


async def _loosening_does_not_widen(env: Env) -> None:
    """D1: Block -> Allow and Ask -> Allow mid-run; new runs may."""
    await env.set_choice("desktop_control", "allow")
    await env.set_choice("send", "block")
    env.driver.label = "Send reply"
    run = env.new_run("full_auto")
    assert not (await env.call(run, "desktop_look", {})).is_error
    await env.set_choice("send", "allow")  # loosening, with proof
    refused = await env.call(run, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
    assert refused.is_error and "Blocked by permissions: send" in refused.text
    fresh = env.new_run("full_auto")
    assert not (await env.call(fresh, "desktop_look", {})).is_error
    allowed = await env.call(fresh, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
    assert not allowed.is_error, allowed
    await env.set_choice("send", "ask")
    asking = env.new_run("full_auto")
    assert not (await env.call(asking, "desktop_look", {})).is_error
    await env.set_choice("send", "allow")
    task = asyncio.create_task(
        env.call(asking, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
    )
    pending = await env.await_card(task, asking)
    assert pending is not None and pending.categories == ("desktop_control", "send")
    await env.decide(pending.id, False)
    assert (await task).is_error


async def _narrowing_applies_at_once(env: Env) -> None:
    """D2: Allow -> Ask mid-batch and Full Auto -> Ask Risky mid-run."""
    env.write_policy(ALL_ALLOW)
    env.driver.label = "Send reply"
    run = env.new_run("full_auto")
    assert not (await env.call(run, "desktop_look", {})).is_error
    decision = await env.gate.check(
        run.run,
        "desktop_act",
        # The batch's allowed decision, re-checked at dispatch.
        ToolTarget("", "click", "AXButton", "Send reply", app_bundle_id="test.editor"),
    )
    assert decision.allowed and decision.live is not None and decision.live() is None
    await env.set_choice("send", "ask")
    refusal = decision.live()
    assert refusal is not None and refusal.kind == "permissions_changed"
    # The next call opens the card the batch could not.
    task = asyncio.create_task(
        env.call(run, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
    )
    pending = await env.await_card(task, run)
    assert pending is not None and pending.categories == ("desktop_control", "send")
    await env.decide(pending.id, False)
    assert (await task).is_error
    # Mode narrowed mid-run: the remaining risky step asks.
    env.write_policy({**ALL_ALLOW, "send": "inherit"})
    chat = env.new_run("full_auto")
    assert not (await env.call(chat, "desktop_look", {})).is_error
    await env.set_mode(chat.conversation_id, "ask_risky")
    task = asyncio.create_task(
        env.call(chat, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
    )
    pending = await env.await_card(task, chat)
    assert pending is not None and pending.categories == ("desktop_control", "send")
    await env.decide(pending.id, False)
    assert (await task).is_error
    # Mode loosened mid-run does not widen the run in progress.
    risky = env.new_run("ask_risky")
    assert not (await env.call(risky, "desktop_look", {})).is_error
    await env.set_mode(risky.conversation_id, "full_auto")
    task = asyncio.create_task(
        env.call(risky, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
    )
    pending = await env.await_card(task, risky)
    assert pending is not None, "a loosened mode widened a run in progress"
    await env.decide(pending.id, False)
    assert (await task).is_error


@pytest.mark.parametrize("category", ["web_browsing", "desktop_control", "memory"])
def test_mid_run_block_expires_the_card(
    tmp_path: Path, browser: Path, page: Page, category: CategoryId
) -> None:
    """A mid-run Block expires the pending card and refuses the step."""

    async def scenario() -> None:
        env = Env(tmp_path / category, browser, page.url, None)
        async with env.open():
            choices = dict(ALL_ALLOW)
            choices[category] = "ask"
            env.write_policy(choices)
            run = env.new_run("full_auto")
            task = asyncio.create_task(env.probe_call(run, category))
            pending = await env.await_card(task, run)
            assert pending is not None
            await env.set_choice(category, "block")
            result = await task
            assert result.is_error and f"Blocked by permissions: {category}" in result.text
            expired = [row for row in env.store.list(["expired"], 10) if row.id == pending.id]
            assert expired, "the card was not expired by the Block"

    asyncio.run(scenario())


def test_in_flight_run_takes_the_stricter_rule(tmp_path: Path, browser: Path, page: Page) -> None:
    async def scenario() -> None:
        env = Env(tmp_path / "stricter", browser, page.url, None)
        async with env.open():
            await _loosening_does_not_widen(env)
            await _narrowing_applies_at_once(env)

    asyncio.run(scenario())


async def _second_device_mid_run(env: Env) -> None:
    """A second device asks, blocks and loosens during one run."""
    second = fresh_credentials(env.settings.database_path, "second")
    env.write_policy(ALL_ALLOW)
    env.driver.label = "Send reply"
    run = env.new_run("full_auto")
    assert not (await env.call(run, "desktop_look", {})).is_error
    await env.patch_choice("send", "ask", second)
    task = asyncio.create_task(
        env.call(run, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
    )
    pending = await env.await_card(task, run)
    assert pending is not None and pending.categories == ("desktop_control", "send")
    await env.patch_choice("send", "block", second)
    result = await task
    assert result.is_error and "Blocked by permissions: send" in result.text
    # The second device loosens with its own proof; a run that started
    # under the Block stays shut, a fresh run may go.
    await env.patch_choice("send", "block", second)
    blocked_run = env.new_run("full_auto")
    assert not (await env.call(blocked_run, "desktop_look", {})).is_error
    await env.patch_choice("send", "allow", second)
    refused = await env.call(
        blocked_run, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]}
    )
    assert refused.is_error and "Blocked by permissions: send" in refused.text
    fresh = env.new_run("full_auto")
    assert not (await env.call(fresh, "desktop_look", {})).is_error
    allowed = await env.call(fresh, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
    assert not allowed.is_error, allowed


async def _patch_racing_the_gate(env: Env) -> None:
    """A Block landing under a pending card: Allow on it still refuses.

    The PATCH route expires the card itself; writing the Block
    directly simulates the race where the card is still pending when
    the owner allows it, and the gate re-reads before dispatch.
    """
    env.write_policy({**ALL_ALLOW, "send": "ask"})
    env.driver.label = "Send reply"
    env.driver.applied = []
    run = env.new_run("full_auto")
    assert not (await env.call(run, "desktop_look", {})).is_error
    task = asyncio.create_task(
        env.call(run, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
    )
    pending = await env.await_card(task, run)
    assert pending is not None
    with sqlite3.connect(env.settings.database_path) as connection, connection:
        connection.execute(
            "UPDATE permission_policy SET send = 'block', revision = revision + 1 WHERE id = 1"
        )
    assert env.raw_choice("send") == b"block"
    await env.decide(pending.id, True)
    result = await task
    assert result.is_error and "Blocked by permissions: send" in result.text
    assert env.driver.applied == []


def test_second_device_and_racing_patch(tmp_path: Path, browser: Path, page: Page) -> None:
    async def scenario() -> None:
        env = Env(tmp_path / "second", browser, page.url, None)
        async with env.open():
            await _second_device_mid_run(env)
            await _patch_racing_the_gate(env)

    asyncio.run(scenario())


async def _corrupt(env: Env, break_it: str) -> None:
    env.write_policy(ALL_ALLOW)
    with sqlite3.connect(env.settings.database_path) as connection, connection:
        if break_it == "invalid":
            connection.execute("PRAGMA ignore_check_constraints = ON")
            connection.execute("UPDATE permission_policy SET send = 'bogus' WHERE id = 1")
        elif break_it == "missing":
            connection.execute("DELETE FROM permission_policy WHERE id = 1")
        else:
            connection.execute("ALTER TABLE permission_policy RENAME TO policy_gone")
    run = env.new_run("full_auto")
    env.driver.label = "Send reply"
    result = await env.probe_call(run, "send")
    assert result.is_error, (break_it, result)
    if break_it == "invalid":
        # An invalid stored value is reported as Block.
        assert "Blocked by permissions: send" in result.text, result
        assert str((await env.choices())["send"]) == "invalid"
    else:
        assert "unreadable" in result.text, result
    assert env.store.list(["pending"], 10) == []


@pytest.mark.parametrize("break_it", ["invalid", "missing", "unreadable"])
def test_corrupt_policy_refuses(tmp_path: Path, browser: Path, page: Page, break_it: str) -> None:
    async def scenario() -> None:
        env = Env(tmp_path / break_it, browser, page.url, None)
        async with env.open():
            await _corrupt(env, break_it)

    asyncio.run(scenario())


async def _tainted(env: Env, category: CategoryId) -> None:
    """One tainted case per category, taint set through the wrapper."""
    env.write_policy(ALL_ALLOW)
    run = env.new_run("full_auto")
    await env.taint(run)
    if category == "memory":
        # A tainted memory write asks even under Allow.
        task = asyncio.create_task(env.probe_call(run, category))
        pending = await env.await_card(task, run)
        assert pending is not None and pending.categories == ("memory",)
        await env.decide(pending.id, False)
        assert (await task).is_error
        return
    if category == "run_commands":
        # Taint raises Allow to Ask for run_commands, and only there.
        assert gate_result(category, "allow", "full_auto", run.run.taint.is_set()) == "ask"
        assert gate_result(category, "block", "full_auto", True) == "block"
        assert gate_result(category, "ask", "full_auto", True) == "ask"
        return
    # Taint changes nothing for the other categories.
    await env.expect_probe(run, category, ALL_ALLOW, "full_auto")


@pytest.mark.parametrize("category", CATEGORIES)
def test_taint_rows(tmp_path: Path, browser: Path, page: Page, category: CategoryId) -> None:
    async def scenario() -> None:
        env = Env(tmp_path / f"taint-{category}", browser, page.url, None)
        async with env.open():
            await _tainted(env, category)

    asyncio.run(scenario())


def test_memory_recall_ask_never_asks_block_refuses(
    tmp_path: Path, browser: Path, page: Page
) -> None:
    """D3: Block also refuses recall; Ask does not ask for a read."""

    async def scenario() -> None:
        env = Env(tmp_path / "recall", browser, page.url, None)
        async with env.open():
            env.write_policy({**ALL_ALLOW, "memory": "ask"})
            run = env.new_run("full_auto")
            asked = await env.call(run, "memory_recall", {"query": "tea"})
            assert not asked.is_error, asked
            assert env.store.list(["pending"], 10) == []
            env.write_policy({**ALL_ALLOW, "memory": "block"})
            refused = await env.call(env.new_run("full_auto"), "memory_recall", {"query": "tea"})
            assert refused.is_error and "Blocked by permissions: memory" in refused.text
            assert env.store.list(["pending"], 10) == []

    asyncio.run(scenario())
