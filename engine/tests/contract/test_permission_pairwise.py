"""Two categories combined, and the extra routes (task 367 part 1).

The pairwise table is gate-level: carrier (web_browsing via
``browser_act``, desktop_control via ``desktop_act``) by risk
(payment, send, delete, system_settings), every choice for both --
carrier Inherit included, the owner's real default -- in both modes.
The expected decision is the higher rank from the independent table,
and an Ask card carries both categories in catalog order. The extra
``system_settings`` routes (a SOUL.md write, a local-network page, Return
in a terminal) and tainted goal/schedule writes go through the real
tools over LocalMcp. A guard walks the registry so ``run_commands``
cannot gain a tool while its probe is still ``gate_result``-only, and
``classify()`` is checked against every probe target.
"""

import asyncio
from pathlib import Path

import pytest

from contract.conftest import Page
from contract.harness import Env
from contract.table import CHOICES, MODES, expected, probe_targets
from maxd.agent.gate.classifier import RiskCategory, classify
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.registry import JsonObject
from maxd.agent.tools.targets import classifier_target
from maxd.schedules.models import ApprovalMode
from maxd.store.policy import CATEGORIES, CategoryId, Choice

RISKS: tuple[CategoryId, ...] = ("payment", "send", "delete", "system_settings")
LABELS: dict[CategoryId, str] = {
    "payment": "Pay now",
    "send": "Send reply",
    "delete": "Delete item",
    "system_settings": "",
}


def _target(carrier: CategoryId, risk: CategoryId, page_url: str) -> tuple[str, ToolTarget]:
    if carrier == "web_browsing":
        if risk == "system_settings":
            return "browser_navigate", ToolTarget(page_url, "navigate")
        return "browser_act", ToolTarget("https://shop.example/", "click", "button", LABELS[risk])
    if risk == "system_settings":
        return "desktop_act", ToolTarget(
            "", "press", "AXTextArea", "", app_bundle_id="com.apple.Terminal", key="return"
        )
    return "desktop_act", ToolTarget(
        "", "click", "AXButton", LABELS[risk], app_bundle_id="test.editor"
    )


async def _pairwise(env: Env, page: Page) -> None:
    for carrier in ("web_browsing", "desktop_control"):
        for risk in RISKS:
            tool, target = _target(carrier, risk, page.url)
            # The classifier resolves this target to the risk intended.
            assert classify(classifier_target(tool, target)).category == RiskCategory(risk)
            for carrier_choice in CHOICES:
                for risk_choice in CHOICES:
                    for mode in MODES:
                        await _pair(
                            env, carrier, risk, tool, target, carrier_choice, risk_choice, mode
                        )


async def _pair(
    env: Env,
    carrier: CategoryId,
    risk: CategoryId,
    tool: str,
    target: ToolTarget,
    carrier_choice: Choice,
    risk_choice: Choice,
    mode: ApprovalMode,
) -> None:
    choices: dict[CategoryId, Choice] = {item: "allow" for item in CATEGORIES}
    choices[carrier] = carrier_choice
    choices[risk] = risk_choice
    env.write_policy(choices)
    handle = env.new_run(mode)
    want = max(
        (expected(carrier, carrier_choice, mode), expected(risk, risk_choice, mode)),
        key=lambda result: {"allow": 0, "ask": 1, "block": 2}[result],
    )
    before = env.approval_count()
    task = asyncio.create_task(env.gate.check(handle.run, tool, target))
    pending = await env.await_card(task, handle)
    label = (carrier, risk, carrier_choice, risk_choice, mode)
    if pending is not None:
        assert want == "ask", label
        assert pending.categories == tuple(c for c in CATEGORIES if c in (carrier, risk)), label
        await env.decide(pending.id, False)
        assert not (await task).allowed, label
        assert env.approval_count() == before + 1, label
        return
    decision = await task
    assert env.approval_count() == before, label
    assert decision.allowed == (want == "allow"), (label, decision.reason)
    if want == "block":
        assert "Blocked by permissions" in decision.reason, label
    else:
        assert want == "allow", label


def test_pairwise_carrier_by_risk(tmp_path: Path, browser: Path, page: Page) -> None:
    async def scenario() -> None:
        env = Env(tmp_path / "pairwise", browser, page.url, None)
        async with env.open():
            await _pairwise(env, page)

    asyncio.run(scenario())


def test_classify_resolves_each_probe_target(page: Page) -> None:
    """Every probe target classifies as the category it probes."""
    tools: dict[CategoryId, str] = {
        "web_browsing": "browser_navigate",
        "desktop_control": "desktop_look",
        "memory": "memory_write",
        "payment": "desktop_act",
        "send": "desktop_act",
        "delete": "desktop_act",
        "system_settings": "desktop_act",
        "run_commands": "run_commands",
    }
    intended: dict[CategoryId, RiskCategory] = {
        # The web probe's page is loopback, so it is System settings
        # on top of Web browsing; the matrix allows that carrier.
        "web_browsing": RiskCategory.SYSTEM_SETTINGS,
        "desktop_control": RiskCategory.NONE,
        "memory": RiskCategory.NONE,
        "payment": RiskCategory.PAYMENT,
        "send": RiskCategory.SEND,
        "delete": RiskCategory.DELETE,
        "system_settings": RiskCategory.SYSTEM_SETTINGS,
        "run_commands": RiskCategory.NONE,
    }
    for category, target in probe_targets(page.url).items():
        verdict = classify(classifier_target(tools[category], target))
        assert verdict.category == intended[category], (category, verdict)


def test_no_registered_tool_resolves_to_run_commands(
    tmp_path: Path, browser: Path, page: Page
) -> None:
    """Guard: task 321 cannot land a run_commands tool without a probe.

    With run_commands Block and everything else Allow, no registered
    tool's benign call may be refused for run_commands while its probe
    is still ``gate_result``-only.
    """

    async def scenario() -> None:
        env = Env(tmp_path / "guard", browser, page.url, None)
        async with env.open():
            choices: dict[CategoryId, Choice] = {item: "allow" for item in CATEGORIES}
            choices["run_commands"] = "block"
            env.write_policy(choices)
            handle = env.new_run("full_auto")
            for spec in env.registry.specs:
                target = ToolTarget("https://example.test/", "act", "button", "Refresh")
                decision = await env.gate.check(handle.run, spec.name, target)
                assert "run_commands" not in decision.reason, spec.name

    asyncio.run(scenario())


async def _soul_write(env: Env) -> None:
    """A SOUL.md write is Memory plus System settings and always asks."""
    choices: dict[CategoryId, Choice] = {item: "allow" for item in CATEGORIES}
    handle = env.new_run("full_auto")
    snapshot = env.files.snapshot("soul")
    content = snapshot.data.decode("utf-8") + "- Contract probe.\n"
    arguments: JsonObject = {"file": "soul", "revision": snapshot.revision, "content": content}
    before = env.approval_count()
    task = asyncio.create_task(env.call(handle, "memory_write", arguments))
    pending = await env.await_card(task, handle)
    assert pending is not None and pending.categories == ("memory", "system_settings")
    await env.decide(pending.id, False)
    assert (await task).is_error
    assert env.approval_count() == before + 1
    for blocker in ("memory", "system_settings"):
        env.write_policy({**choices, blocker: "block"})
        refused = await env.call(env.new_run("full_auto"), "memory_write", arguments)
        assert refused.is_error and f"Blocked by permissions: {blocker}" in refused.text
    assert env.approval_count() == before + 1


async def _local_page(env: Env, page: Page) -> None:
    """A local-network page is System settings, navigate and reads."""
    choices: dict[CategoryId, Choice] = {item: "allow" for item in CATEGORIES}
    env.write_policy({**choices, "system_settings": "ask"})
    handle = env.new_run("full_auto")
    hits = len(page.hits)
    task = asyncio.create_task(env.call(handle, "browser_navigate", {"url": page.url}))
    pending = await env.await_card(task, handle)
    assert pending is not None and pending.categories == ("web_browsing", "system_settings")
    await env.decide(pending.id, True)
    assert not (await task).is_error
    # Tighten mid-run: the read tools ask under the new rule too.
    env.write_policy({**choices, "system_settings": "ask"})
    look_task = asyncio.create_task(env.call(handle, "browser_look", {}))
    look_pending = await env.await_card(look_task, handle)
    assert look_pending is not None
    assert look_pending.categories == ("web_browsing", "system_settings")
    await env.decide(look_pending.id, False)
    assert (await look_task).is_error
    env.write_policy({**choices, "system_settings": "block"})
    refused = await env.call(env.new_run("full_auto"), "browser_navigate", {"url": page.url})
    assert refused.is_error and "Blocked by permissions: system_settings" in refused.text
    assert len(page.hits) == hits + 1, "the blocked navigation reached the page"


async def _terminal_return(env: Env) -> None:
    """Return in a terminal is System settings through desktop_act."""
    choices: dict[CategoryId, Choice] = {item: "allow" for item in CATEGORIES}
    env.write_policy({**choices, "system_settings": "ask"})
    handle = env.new_run("full_auto")
    env.driver.app, env.driver.role, env.driver.label = "com.apple.Terminal", "AXTextArea", ""
    assert not (await env.call(handle, "desktop_look", {})).is_error
    step: JsonObject = {"action": "press", "ref": "a1", "key": "return"}
    task = asyncio.create_task(env.call(handle, "desktop_act", {"steps": [step]}))
    pending = await env.await_card(task, handle)
    assert pending is not None and pending.categories == ("desktop_control", "system_settings")
    await env.decide(pending.id, False)
    assert (await task).is_error
    assert env.driver.applied == []


async def _tainted_writes(env: Env) -> None:
    """Tainted goal/schedule writes carry Memory; untainted they do not."""
    choices: dict[CategoryId, Choice] = {item: "allow" for item in CATEGORIES}
    env.write_policy(choices)
    clean = env.new_run("full_auto")
    goal: JsonObject = {"title": "Contract goal", "category": "test"}
    assert not (await env.call(clean, "goal_create", goal)).is_error
    writes: tuple[tuple[str, JsonObject], ...] = (
        ("goal_create", {"title": "Tainted goal", "category": "test"}),
        (
            "schedule_create",
            {
                "prompt": "contract schedule",
                "kind": "once",
                "run_at": "2999-01-01T00:00:00Z",
                "timezone": "Etc/UTC",
            },
        ),
    )
    for tool, arguments in writes:
        # A denied card sticks for its run, so each write gets a fresh
        # tainted run.
        handle = env.new_run("full_auto")
        await env.taint(handle)
        task = asyncio.create_task(env.call(handle, tool, arguments))
        pending = await env.await_card(task, handle)
        assert pending is not None and pending.categories == ("memory",), (
            tool,
            task.result() if task.done() else "pending",
        )
        await env.decide(pending.id, False)
        assert (await task).is_error, tool
    env.write_policy({**choices, "memory": "block"})
    blocked = env.new_run("full_auto")
    await env.taint(blocked)
    refused = await env.call(blocked, "goal_create", {"title": "Blocked", "category": "test"})
    assert refused.is_error and "Blocked by permissions: memory" in refused.text


def test_extra_system_settings_routes_and_tainted_writes(
    tmp_path: Path, browser: Path, page: Page
) -> None:
    async def scenario() -> None:
        env = Env(tmp_path / "routes", browser, page.url, None)
        async with env.open():
            await _soul_write(env)
            await _local_page(env, page)
            await _terminal_return(env)
            await _tainted_writes(env)

    asyncio.run(scenario())


@pytest.mark.parametrize("category", CATEGORIES)
def test_every_category_has_a_probe(category: CategoryId) -> None:
    from contract.table import APPLICABLE

    assert category in APPLICABLE
