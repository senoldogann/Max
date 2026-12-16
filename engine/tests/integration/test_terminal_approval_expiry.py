"""Task 846: terminal approval cleanup must not block other requests on SQLite."""

import asyncio
import sqlite3
import threading
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.types import Approval
from maxd.providers.base import Done, StreamEvent
from maxd.secret_requests.broker import SecretBroker
from maxd.secret_requests.types import SecretRequest, SecretRequestInput
from maxd.secret_requests.vault_seam import SecretSaveRequest
from maxd.store import ConversationStore, RunStore, approvals
from maxd.store.secret_requests import SecretRequestStore
from support.policy_fixture import PolicyFixture
from support.progress_fixture import make_launcher, make_settings
from support.secret_fixture import FakeVault
from support.waits import HANG_GUARD_SECONDS


class _ExpiryGate:
    def __init__(self, path: Path, monkeypatch: pytest.MonkeyPatch, fence: bool) -> None:
        self.locked = threading.Event()
        self.unlock = threading.Event()
        self.unlocked = threading.Event()
        self.proceed = threading.Event()
        self.entered = asyncio.Future[int]()
        loop = asyncio.get_running_loop()
        main = threading.get_ident()
        original = approvals.connect

        def connect(database: Path) -> sqlite3.Connection:
            db = original(database)
            if database == path:
                db.set_trace_callback(trace)
            return db

        def trace(sql: str) -> None:
            if "UPDATE approvals SET status='expired'" not in sql or " WHERE run_id=" not in sql:
                return
            writer = threading.get_ident()
            loop.call_soon_threadsafe(self.entered.set_result, writer)
            if writer == main:
                # The old writer must fail its assertion, not wedge the loop.
                self.unlock.set()
            elif fence:
                self.proceed.wait(HANG_GUARD_SECONDS)

        def hold() -> None:
            with closing(sqlite3.connect(path)) as db:
                db.execute("BEGIN IMMEDIATE")
                self.locked.set()
                self.unlock.wait(HANG_GUARD_SECONDS)
                db.rollback()
            self.unlocked.set()

        monkeypatch.setattr(approvals, "connect", connect)
        self.thread = threading.Thread(target=hold)


class _Provider:
    def __init__(self) -> None:
        self.started, self.finish = asyncio.Event(), asyncio.Event()

    async def stream(self, *_args: object, **_kwargs: object) -> AsyncIterator[StreamEvent]:
        self.started.set()
        await self.finish.wait()
        yield Done()


class _Armed:
    def __init__(self) -> None:
        self.card = asyncio.Future[Approval]()
        self.secret = asyncio.Future[SecretRequest]()

    async def secret_needed(self, card: SecretRequest) -> None:
        self.secret.set_result(card)

    async def approval_needed(self, card: Approval) -> None:
        self.card.set_result(card)


class _HeldVault(FakeVault):
    def __init__(self) -> None:
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.stored = asyncio.Event()

    async def save(self, request: SecretSaveRequest) -> str:
        if not self.entered.is_set():
            self.entered.set()
            await self.release.wait()
        entry = await super().save(request)
        self.stored.set()
        return entry


@pytest.mark.parametrize("stop", [False, True])
@pytest.mark.parametrize("fence", [False, True])
def test_busy_terminal_expires_card_before_end_without_blocking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: bool, fence: bool
) -> None:
    """The #752 paired-lock probe found terminal approval expiry blocking the loop."""

    async def scenario() -> None:
        make_settings(tmp_path)
        fixture = PolicyFixture(tmp_path, 60)
        fixture.set_policy("web_browsing", "ask")
        provider = _Provider()
        vault = _HeldVault()
        secret_store = SecretRequestStore(fixture.settings.database_path)
        secrets = SecretBroker(secret_store, 60, vault)
        launcher = make_launcher(fixture.settings, provider, fixture.tokens, fixture.broker)
        monkeypatch.setattr(launcher, "_secret_broker", secrets)
        pinned = asyncio.Future[RunContext]()
        mint = fixture.tokens.mint

        def capture(run: RunContext) -> str:
            pinned.set_result(run)
            return mint(run)

        monkeypatch.setattr(fixture.tokens, "mint", capture)
        chat = ConversationStore(fixture.settings.database_path).create_conversation("chat")
        run_id = launcher.interactive(chat.id, "first", None)
        assert run_id is not None
        run = await pinned
        await provider.started.wait()
        armed = _Armed()
        monkeypatch.setattr(fixture.broker, "notify", armed)
        monkeypatch.setattr(secrets, "notify", armed)
        task = next(iter(launcher.tasks))
        store = RunStore(fixture.settings.database_path)
        secret_wait = asyncio.create_task(
            secrets.request(
                SecretRequestInput(run_id, "Fixture", "test", "example.com", "password")
            )
        )
        secret_card = await armed.secret
        saving = asyncio.create_task(
            secrets.save(secret_card.id, "fixture", fixture.device_id, None)
        )
        await vault.entered.wait()
        check = asyncio.create_task(
            fixture.gate.check(
                run, "browser_navigate", ToolTarget("https://example.com", "navigate")
            )
        )
        card = await armed.card
        gate = _ExpiryGate(fixture.settings.database_path, monkeypatch, fence)
        gate.thread.start()
        try:
            assert await asyncio.to_thread(gate.locked.wait, HANG_GUARD_SECONDS)
            ending = asyncio.create_task(launcher.stop(run_id, reason="owner")) if stop else None
            if not stop:
                provider.finish.set()
            assert await gate.entered != threading.get_ident()
            assert not gate.unlocked.is_set() and not task.done()
            # In the fence case the trace still holds expiry before UPDATE.
            gate.unlock.set()
            if fence:
                assert await asyncio.to_thread(gate.unlocked.wait, HANG_GUARD_SECONDS)
                assert fixture.broker.decide(card.id, True, fixture.device_id, None) is None
                assert (
                    await secrets.save(secret_card.id, "later fixture", fixture.device_id, None)
                    is None
                )
                vault.release.set()
                await vault.stored.wait()
                assert not saving.done()  # The owner's receipt waits for the ref-free expiry.
                assert fixture.store.status_of(card.id) == "pending"
                assert [row.id for row in secret_store.list(["pending"], 10)] == [secret_card.id]
                fixture.set_policy("web_browsing", "block")
                await asyncio.to_thread(fixture.broker.expire_category, "web_browsing")
            gate.proceed.set()
            if ending is not None:
                assert await ending == "stopped"
            else:
                await task
            vault.release.set()
            saved = await saving
            assert saved is not None and saved.status == "saved" and saved.entry_ref is None
            assert len(vault.saves) == 1
            with pytest.raises(asyncio.CancelledError):
                await check
            with pytest.raises(asyncio.CancelledError):
                await secret_wait
            events = [e for e in store.list_events(run_id, 0) if e.type != "text_delta"]
            terminal = "error" if stop else "done"
            assert [e.type for e in events] == (
                "secret_requested approval_requested approval_resolved secret_resolved tool_step "
                + terminal
            ).split()
            assert fixture.store.status_of(card.id) == "expired"
            assert events[3].data["status"] == "expired" and events[3].data["entry_ref"] is None
            step = events[4].data
            assert (step["kind"], step["outcome"], step["reason"]) == (
                "approval_ask",
                "stopped",
                "run_ended",
            )
        finally:
            gate.unlock.set()
            gate.proceed.set()
            vault.release.set()
            await asyncio.to_thread(gate.thread.join)
            await launcher.close()
            await asyncio.gather(check, secret_wait, saving, return_exceptions=True)

    asyncio.run(asyncio.wait_for(scenario(), HANG_GUARD_SECONDS))
