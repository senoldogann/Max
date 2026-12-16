"""Teach through the same app route and replay gate the owner uses (task 551)."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from playwright.async_api import CDPSession, Page

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_actions import BrowserActionTools
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.registry import ToolRegistry
from maxd.api.app import create_app_with_mcp
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.types import Approval, ApprovalOpenRefusal, ApprovalRequest
from maxd.browser.driver import BrowserConfig
from maxd.browser.replay_store import RecipeStore
from maxd.browser.replay_trail import ReplayTrail
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.evals.site import (
    ServedSite,
    SiteEndpoint,
    SitePage,
    SiteRecorded,
    SiteTask,
    serve_site,
)
from support.waits import HANG_GUARD_SECONDS

_SITE = SiteTask(
    id="teach-round-trip",
    goal="",
    pages=(
        SitePage(
            "/form",
            """
<!doctype html><title>Fixture</title>
<main><form onsubmit="event.preventDefault(); fetch('/clicked', {method:'POST',
  headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'action=confirmed'})
  .then(() => document.body.dataset.confirmed = 'yes')">
<button type="submit">Send</button></form></main>""",
        ),
    ),
    endpoints=(SiteEndpoint("/clicked", "Done"),),
    expect=SiteRecorded("/clicked", 2, {"action": "confirmed"}),
)


class _FixtureBrowser(BrowserService):
    page: Page | None = None

    async def open_teach_tab(self) -> tuple[Page, CDPSession]:
        page, cdp = await super().open_teach_tab()
        self.page = page
        return page, cdp


class _NoProvider:
    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield Done()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Max-API": "3"}


async def _start(local: AsyncClient, phone: AsyncClient, local_token: str) -> str:
    for client in (local, phone):
        version = await client.get("/v1/version")
        assert version.status_code == 200
        assert "browser_teach" in version.json()["features"]
    assert (await phone.get("/v1/browser-teach")).status_code == 200
    assert (await phone.post("/v1/browser-teach/start")).status_code == 404
    assert (await local.post("/v1/browser-teach/start", headers=phone.headers)).status_code == 403
    no_version = await local.post(
        "/v1/browser-teach/start",
        headers={"X-Max-API": "2", "Authorization": f"Bearer {local_token}"},
    )
    assert no_version.status_code == 426
    started = await local.post("/v1/browser-teach/start")
    assert started.status_code == 200, started.text
    phone_state = (await phone.get("/v1/browser-teach")).json()
    assert phone_state["phase"] == "recording" and phone_state["lesson_id"] is None
    assert (await local.post("/v1/browser-teach/start")).status_code == 409
    return cast(str, started.json()["lesson_id"])


async def _teach_and_save(
    local: AsyncClient, browser: _FixtureBrowser, url: str, lesson: str
) -> None:
    body = {"lesson_id": lesson}
    premature = await local.post("/v1/browser-teach/save", json={**body, "name": "confirmed"})
    assert premature.status_code == 409
    page = browser.page
    assert page is not None
    session = await browser.session()
    assert session.active_run() is None
    await page.goto(url)
    await page.locator("max-browser-lesson").wait_for(state="attached")
    async with page.expect_response(lambda response: response.url.endswith("/clicked")):
        await page.get_by_role("button", name="Send").click()
    stopped = await local.post("/v1/browser-teach/stop", json=body)
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["phase"] == "review"
    assert stopped.json()["review"] == ["click"]
    wrong_lesson = await local.post(
        "/v1/browser-teach/save", json={"lesson_id": "f" * 32, "name": "confirmed"}
    )
    assert wrong_lesson.status_code == 409
    saved = await local.post("/v1/browser-teach/save", json={**body, "name": "confirmed"})
    assert saved.status_code == 200 and saved.json()["phase"] is None


class _ObservedBroker(ApprovalBroker):
    def __init__(self, path: Path) -> None:
        super().__init__(ApprovalStore(path), HANG_GUARD_SECONDS)
        self.opening: asyncio.Queue[Approval] = asyncio.Queue()

    async def _open(
        self, approval_id: str, request: ApprovalRequest
    ) -> tuple[Approval | None, ApprovalOpenRefusal | None]:
        result = await super()._open(approval_id, request)
        if result[0] is not None:
            self.opening.put_nowait(result[0])
        return result


async def _replay(
    browser: BrowserService, store: RecipeStore, database: Path, site: ServedSite, device_id: int
) -> None:
    broker = _ObservedBroker(database)
    tokens = RunTokens()
    gate = ApprovalGate(broker, tokens, PolicyStore(database))
    trail = ReplayTrail()
    web = BrowserTools(browser, gate, trail).registry()
    tools = BrowserActionTools(browser, gate, web, trail, store).registry()
    chat = ConversationStore(database).create_conversation("fixture")
    run = RunContext(
        RunStore(database).create_run(chat.id).id,
        "ask_risky",
        None,
        chat.id,
        ConversationTaint(False),
    )
    tokens.mint(run)
    async with asyncio.TaskGroup() as group:
        replay = group.create_task(tools.call(run, "browser_action_run", {"name": "confirmed"}))
        while True:
            approval = await broker.opening.get()
            assert approval.run_id == run.run_id and len(site.taken()) == 1
            assert broker.decide(approval.id, True, device_id, None) is not None
            if approval.category == "send":
                break
            assert approval.category == "system_settings"
    result = replay.result()
    assert not result.is_error, result.text
    session = await browser.session()
    page = session.page_of(run.run_id)
    assert page is not None
    await page.wait_for_function("document.body.dataset.confirmed === 'yes'")


def test_mac_can_teach_save_and_replay_phone_can_only_read(tmp_path: Path) -> None:
    with serve_site(_SITE) as site:

        async def scenario() -> None:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                settings = Settings(data_dir=tmp_path)
                config = BrowserConfig(
                    tmp_path / "profile", tmp_path / "runs", channel=None, headless=True
                )
                browser = _FixtureBrowser(config, None, HANDOFF_KEEP_SECONDS)
                mcp = LocalMcp(browser, ToolRegistry(()), RunTokens())
                app = create_app_with_mcp(settings, _NoProvider(), mcp)
                store = DeviceTokenStore(settings.database_path)
                local_token = store.replace_local_token("test Mac")
                phone_token = store.create_device_token("test phone")
                tailnet = cast(FastAPI, app.state.tailnet_app)
                async with (
                    app.router.lifespan_context(app),
                    AsyncClient(
                        transport=ASGITransport(app=app),
                        base_url="http://max",
                        headers=_auth(local_token),
                    ) as local,
                    AsyncClient(
                        transport=ASGITransport(app=tailnet),
                        base_url="http://phone",
                        headers=_auth(phone_token),
                    ) as phone,
                ):
                    lesson = await _start(local, phone, local_token)
                    await _teach_and_save(local, browser, site.address + "/form", lesson)
                    recipes = RecipeStore(tmp_path / "browser-actions")
                    assert recipes.load("confirmed") is not None
                    local_device = store.lookup(local_token)
                    assert local_device is not None
                    await _replay(browser, recipes, settings.database_path, site, local_device.id)
                    assert len(site.taken()) == 2

        asyncio.run(scenario())
