"""Task 850: an admitted vault write is receipted without resuming its stopped run."""

import asyncio
import threading
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.secret_requests.vault_seam import SecretSaveRequest
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.approvals import ApprovalStore
from support.approval_fixture import start_run
from support.secret_fixture import ENTRY_REF, FakeVault, pending_secret, secret_fixture
from support.waits import HANG_GUARD_SECONDS

VALUE = "synthetic-secret-save-teardown"


class _HeldVault(FakeVault):
    def __init__(self) -> None:
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.stored = asyncio.Event()
        self.attempts = 0

    async def save(self, request: SecretSaveRequest) -> str:
        self.attempts += 1
        if self.attempts == 1:
            self.entered.set()
            await self.release.wait()
        entry = await super().save(request)
        self.stored.set()
        return entry


@pytest.mark.parametrize("disconnect", [False, True])
def test_pre_stop_save_is_recorded_without_attaching_to_run(
    tmp_path: Path, disconnect: bool
) -> None:
    """The #846 control left a successful admitted vault write with an empty card."""

    async def scenario() -> None:
        vault = _HeldVault()
        async with secret_fixture(tmp_path, seam=vault) as (client, fake, _, store, tasks, _app):
            _, run_id = await start_run(client, "ask_risky")
            pending = await pending_secret(client)
            save_url = f"/v1/secret-requests/{pending['id']}/save"
            saving = asyncio.create_task(client.post(save_url, json={"value": VALUE}))
            try:
                await vault.entered.wait()
                if disconnect:
                    saving.cancel()
                stopped = await client.post(f"/v1/runs/{run_id}/stop")
                assert stopped.status_code in (200, 204), stopped.text
                await asyncio.gather(*tasks, return_exceptions=True)
                runs = RunStore(Settings(data_dir=tmp_path).database_path)
                before = runs.list_events(run_id, 0)
                assert [e.type for e in before] == ["secret_requested", "secret_resolved", "error"]
                assert before[1].data["status"] == "expired"
                assert before[1].data["entry_ref"] is None
                refused = await client.post(save_url, json={"value": "late synthetic value"})
                assert refused.status_code == 409
                if disconnect:
                    saving.cancel()  # A second disconnect signal while the write is still held.
                vault.release.set()
                if disconnect:
                    with pytest.raises(asyncio.CancelledError):
                        await saving
                else:
                    response = await saving
                    assert response.status_code == 200, response.text
                    assert response.json()["status"] == "saved"
                    assert response.json()["entry_ref"] is None
                [row] = store.list(["saved"], 10)
                assert row.id == pending["id"] and row.entry_ref == ENTRY_REF
                ledger = await client.get("/v1/secret-requests?status=saved")
                assert ledger.status_code == 200 and ledger.json()[0]["entry_ref"] == ENTRY_REF
                assert VALUE not in ledger.text
                assert len(vault.saves) == vault.attempts == 1 and fake.results.empty()
                assert runs.list_events(run_id, 0) == before
                assert VALUE not in str(before)
            finally:
                vault.release.set()
                await asyncio.gather(saving, return_exceptions=True)

    asyncio.run(scenario())


def test_receipt_waits_for_expiry_of_an_independent_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 850: do not skip the expiry event when a Save beats broker cleanup."""

    async def scenario() -> None:
        vault = _HeldVault()
        async with secret_fixture(tmp_path, seam=vault) as (client, fake, _, store, _tasks, _app):
            expiry_entered = asyncio.Event()
            allow_expiry = threading.Event()
            loop = asyncio.get_running_loop()
            expire_run = ApprovalStore.expire_run

            def held_expiry(approval: ApprovalStore, run_id: str) -> None:
                loop.call_soon_threadsafe(expiry_entered.set)
                assert allow_expiry.wait(HANG_GUARD_SECONDS)
                expire_run(approval, run_id)

            # Keep the secret waiter independent, as with a separate MCP
            # request. Stopping the provider does not cancel it directly.
            independent: list[asyncio.Task[ToolResult]] = []
            call = fake.registry.call

            async def detached(run: RunContext, name: str, arguments: JsonObject) -> ToolResult:
                task = asyncio.create_task(call(run, name, arguments))
                independent.append(task)
                return await asyncio.shield(task)

            monkeypatch.setattr(ApprovalStore, "expire_run", held_expiry)
            monkeypatch.setattr(fake.registry, "call", detached)
            _, run_id = await start_run(client, "ask_risky")
            pending = await pending_secret(client)
            save_url = f"/v1/secret-requests/{pending['id']}/save"
            saving = asyncio.create_task(client.post(save_url, json={"value": VALUE}))
            await vault.entered.wait()
            stop = asyncio.create_task(client.post(f"/v1/runs/{run_id}/stop"))
            try:
                await expiry_entered.wait()
                assert [row.id for row in store.list(["pending"], 10)] == [pending["id"]]
                vault.release.set()
                await vault.stored.wait()
                assert not saving.done() and not independent[0].done()
                assert (
                    await client.post(save_url, json={"value": "late value"})
                ).status_code == 409
                allow_expiry.set()
                assert (await stop).status_code in (200, 204)
                assert (await saving).status_code == 200
                assert independent[0].cancelled() and vault.attempts == 1
                [row] = store.list(["saved"], 10)
                assert row.entry_ref == ENTRY_REF
                runs = RunStore(Settings(data_dir=tmp_path).database_path)
                events = runs.list_events(run_id, 0)
                assert [event.type for event in events] == [
                    "secret_requested",
                    "secret_resolved",
                    "error",
                ]
                assert events[1].data["status"] == "expired"
                assert events[1].data["entry_ref"] is None
            finally:
                allow_expiry.set()
                vault.release.set()
                await asyncio.gather(saving, stop, *independent, return_exceptions=True)

    asyncio.run(scenario())


def test_overlapping_save_is_refused_and_vault_failure_allows_retry(tmp_path: Path) -> None:
    """Task 850: one admitted vault write per card; a failed write isn't sticky."""

    async def scenario() -> None:
        vault = _HeldVault()
        vault.unavailable = True
        async with secret_fixture(tmp_path, seam=vault) as (client, fake, _, store, _tasks, _app):
            await start_run(client, "ask_risky")
            pending = await pending_secret(client)
            save_url = f"/v1/secret-requests/{pending['id']}/save"
            saving = asyncio.create_task(client.post(save_url, json={"value": VALUE}))
            try:
                await vault.entered.wait()
                duplicate = await client.post(save_url, json={"value": VALUE})
                assert duplicate.status_code == 409 and vault.attempts == 1
                vault.release.set()
                unavailable = await saving
                assert unavailable.status_code == 503
                assert [row.id for row in store.list(["pending"], 10)] == [pending["id"]]
                assert not vault.saves
                vault.unavailable = False
                saved = await client.post(save_url, json={"value": VALUE})
                assert saved.status_code == 200 and saved.json()["entry_ref"] == ENTRY_REF
                assert [save.value for save in vault.saves] == [VALUE]
                assert ENTRY_REF in await fake.results.get()
            finally:
                vault.release.set()
                await asyncio.gather(saving, return_exceptions=True)

    asyncio.run(scenario())
