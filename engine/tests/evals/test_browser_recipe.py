"""A saved action replays on the local task site with ordinary approvals (Task 550)."""

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_actions import BrowserActionTools, ReplayRunner
from maxd.agent.tools.owner_control import OwnerControlGate, guard_tools
from maxd.agent.tools.registry import JsonObject, JsonValue, ToolRegistry
from maxd.agent.tools.schedule_actions import ScheduledActions
from maxd.api.run_launch import RUN_LIMITS, RunLauncher, RunToolAccess
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.types import Approval, ApprovalOpenRefusal, ApprovalRequest
from maxd.browser.driver import BrowserConfig, parse_snapshot_refs
from maxd.browser.replay_locator import Locator, locator_key
from maxd.browser.replay_recipe import ReplayAddress, ReplayBatch, ReplayRecipe, ReplayStep
from maxd.browser.replay_store import RecipeStore
from maxd.browser.replay_trail import ReplayTrail
from maxd.browser.schedule_replay import ScheduleRecordings
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.policy import PolicyStore
from support.evals.site import ServedSite, SiteRecord, serve_site
from support.evals.site_tasks import CONTACT_FORM
from support.waits import HANG_GUARD_SECONDS


class _Broker(ApprovalBroker):
    def __init__(self, path: Path) -> None:
        super().__init__(ApprovalStore(path), HANG_GUARD_SECONDS)
        self.opening: asyncio.Queue[None] = asyncio.Queue()

    async def _open(
        self, approval_id: str, request: ApprovalRequest
    ) -> tuple[Approval | None, ApprovalOpenRefusal | None]:
        result = await super()._open(approval_id, request)
        if result[0] is not None:
            self.opening.put_nowait(None)
        return result


def _browser(tmp_path: Path) -> BrowserService:
    return BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
        None,
        HANDOFF_KEEP_SECONDS,
    )


async def _record(web: ToolRegistry, run: RunContext, address: str) -> None:
    entered = await web.call(run, "browser_navigate", {"url": address + "/form"})
    assert not entered.is_error, entered.text
    refs = {target.name: ref for ref, target in parse_snapshot_refs(entered.text).items()}
    text: list[JsonValue] = [
        {"action": "type", "ref": refs["Name"], "text": "Ada"},
        {"action": "type", "ref": refs["Message"], "text": "Merhaba"},
    ]
    filled = await web.call(run, "browser_act", {"steps": text})
    assert not filled.is_error, filled.text
    page = await web.call(run, "browser_look", {})
    send = next(
        ref for ref, target in parse_snapshot_refs(page.text).items() if target.name == "Send"
    )
    result = await web.call(run, "browser_act", {"steps": [{"action": "click", "ref": send}]})
    assert not result.is_error, result.text


async def _allow_until_send(
    broker: _Broker,
    run_id: str,
    device_id: int,
    site: ServedSite,
) -> None:
    while True:
        await broker.opening.get()
        (approval,) = broker.store.list(("pending",), 10)
        assert approval.run_id == run_id
        assert len(site.taken()) == 1
        assert broker.decide(approval.id, True, device_id, None) is not None
        if approval.category == "send":
            return
        assert approval.category == "system_settings"  # loopback fixture navigation


async def _record_and_replay(tmp_path: Path, site: ServedSite) -> None:
    database = tmp_path / "max.sqlite3"
    broker = _Broker(database)
    tokens = RunTokens()
    gate = ApprovalGate(broker, tokens, PolicyStore(database))
    browser = _browser(tmp_path)
    try:
        controlled = OwnerControlGate(gate, browser.owner_control)
        trail = ReplayTrail()
        web = guard_tools(
            BrowserTools(browser, controlled, trail).registry(), browser.owner_control
        )
        store = RecipeStore(tmp_path / "recipes")
        tools = BrowserActionTools(browser, controlled, web, trail, store).registry()
        chat = ConversationStore(database).create_conversation(None)
        first = RunContext(
            RunStore(database).create_run(chat.id).id,
            "full_auto",
            None,
            chat.id,
            ConversationTaint(False),
        )
        tokens.mint(first)
        await _record(web, first, site.address)
        saved = await tools.call(first, "browser_action_save", {"name": "contact"})
        assert not saved.is_error, saved.text
        recipe = store.load("contact")
        assert recipe is not None
        on_disk = recipe.model_dump_json()
        assert "Merhaba" not in on_disk and '"ref"' not in on_disk and '"text"' not in on_disk
        values: JsonObject = {
            field.parameter: value
            for field, value in zip(recipe.inputs(), ("Grace", "Hello"), strict=True)
            if field.parameter is not None
        }
        second = RunContext(
            RunStore(database).create_run(chat.id).id,
            "ask_risky",
            None,
            chat.id,
            ConversationTaint(False),
        )
        tokens.mint(second)
        devices = DeviceTokenStore(database)
        devices.create_device_token("fixture device")
        device = devices.list_active()[0]
        args: JsonObject = {"name": "contact", "values": values}
        task = asyncio.create_task(tools.call(second, "browser_action_run", args))
        await _allow_until_send(broker, second.run_id, device.id, site)
        replayed = await task
        assert not replayed.is_error, replayed.text
        assert site.taken()[-1] == SiteRecord("/contact", {"name": "Grace", "message": "Hello"})
        assert len(site.taken()) == 2
    finally:
        await browser.close()


def test_record_replay_and_new_send_approval(tmp_path: Path) -> None:
    with serve_site(CONTACT_FORM) as site:

        async def bounded() -> None:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await _record_and_replay(tmp_path, site)

        asyncio.run(bounded())


def test_missing_locator_stops_with_page_and_no_post(tmp_path: Path) -> None:
    with serve_site(CONTACT_FORM) as site:

        async def scenario() -> None:
            browser = _browser(tmp_path)
            try:
                from support.gates import FullAutoGate

                gate = FullAutoGate()
                trail = ReplayTrail()
                web = BrowserTools(browser, gate, trail).registry()
                store = RecipeStore(tmp_path / "recipes")
                tools = BrowserActionTools(browser, gate, web, trail, store).registry()
                start = ReplayAddress.from_url(site.address + "/form")
                assert start is not None
                recipe = ReplayRecipe(
                    batches=(
                        ReplayBatch(
                            before=start,
                            after=start,
                            steps=(
                                ReplayStep(
                                    action="click",
                                    target=locator_key(Locator("button", "Not on page", ())),
                                ),
                            ),
                        ),
                    )
                )
                assert store.create("missing", recipe)
                result = await tools.call(
                    RunContext(
                        "fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)
                    ),
                    "browser_action_run",
                    {"name": "missing"},
                )
                assert result.is_error and "missing or ambiguous" in result.text
                assert "Contact us" in result.text and not site.taken()
            finally:
                await browser.close()

        async def bounded() -> None:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await scenario()

        asyncio.run(bounded())


class _ScheduleProvider:
    def __init__(
        self,
        address: str,
        tokens: RunTokens,
        browser_tools: ToolRegistry,
        post_count: Callable[[], int],
    ) -> None:
        self.address = address
        self.tokens = tokens
        self.browser_tools = browser_tools
        self.post_count = post_count
        self.calls: list[tuple[int, bool]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        assert mcp is not None
        run = self.tokens.resolve(mcp.token)
        assert run is not None
        replayed = "replayed this firing's saved browser sequence" in system_prompt
        self.calls.append((self.post_count(), replayed))
        if not replayed:
            await _record(self.browser_tools, run, self.address)
        yield TextDelta("The fixture form was processed.")
        yield Done()


def _schedule_launcher(
    settings: Settings,
    provider: _ScheduleProvider,
    tokens: RunTokens,
    broker: _Broker,
    scheduled: ScheduledActions,
    browser: BrowserService,
    now: list[datetime],
) -> RunLauncher:
    return RunLauncher(
        settings,
        provider,
        lambda: None,
        RunToolAccess(
            "http://127.0.0.1:1/mcp",
            tokens,
            False,
            PolicyStore(settings.database_path),
            scheduled,
        ),
        broker,
        RUN_LIMITS,
        lambda: now[0],
        browser,
        disabled_keep_awake(),
    )


def _new_schedule(database: Path, now: datetime) -> tuple[ScheduleStore, DueSlot]:
    schedules = ScheduleStore(database)
    schedule = schedules.create(
        ScheduleSpec(
            prompt="Send the form with Ada and Merhaba.",
            kind="cron",
            cron="0 9 * * *",
            approval_mode="full_auto",
        ),
        now - timedelta(days=1),
    )
    return schedules, DueSlot(schedule, now)


async def _schedule_scenario(tmp_path: Path, site: ServedSite) -> None:
    settings = Settings(data_dir=tmp_path)
    database = settings.database_path
    RunStore(database).initialize()
    MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    broker = _Broker(database)
    tokens = RunTokens()
    gate = ApprovalGate(broker, tokens, PolicyStore(database))
    browser = _browser(tmp_path)
    controlled = OwnerControlGate(gate, browser.owner_control)
    trail = ReplayTrail()
    web = guard_tools(
        BrowserTools(browser, controlled, trail).registry(), browser.owner_control, trail
    )
    scheduled = ScheduledActions(
        ReplayRunner(browser, web),
        trail,
        ScheduleRecordings(tmp_path / "learned"),
        database,
    )
    provider = _ScheduleProvider(site.address, tokens, web, lambda: len(site.taken()))
    now = [datetime(2026, 12, 14, 9, 0, tzinfo=UTC)]
    launcher = _schedule_launcher(settings, provider, tokens, broker, scheduled, browser, now)
    schedules, older = _new_schedule(settings.database_path, now[0])
    schedule = older.schedule
    try:
        for _ in range(3):
            current = schedules.get(schedule.id)
            assert current is not None
            launcher.scheduled(DueSlot(current, now[0]))
            pending = tuple(launcher.tasks)
            assert pending
            await asyncio.gather(*pending)
            now[0] += timedelta(days=1)
        assert provider.calls == [(0, False), (1, False), (3, True)]
        assert site.taken() == (SiteRecord("/contact", {"name": "Ada", "message": "Merhaba"}),) * 3
        # A slow earlier firing cannot claim or erase the later firing's recording.
        old = RunContext("older", "full_auto", schedule.id, "old-chat", ConversationTaint(False))
        assert await scheduled.before(old, older) is None
        await scheduled.done(old, older, None)
        assert scheduled.records.read(schedule.id) is not None
    finally:
        await launcher.close()
        await browser.close()


def test_third_scheduled_firing_replays_before_model_after_two_done_runs(tmp_path: Path) -> None:
    with serve_site(CONTACT_FORM) as site:

        async def bounded() -> None:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await _schedule_scenario(tmp_path, site)

        asyncio.run(bounded())
