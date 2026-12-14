"""A hook test app with a fake secret store, and signed calls to it.

The secret store is a fake: the Keychain path is the Mac's, and the
hook tests run on Linux CI too. ``FakeHookSecrets.reads`` counts
secret reads, so a test can show a refusal came before the read.
"""

import asyncio
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api.app import create_app_with_hook_secrets
from maxd.schedules.hook_secrets import HookSecretError
from maxd.schedules.hooks import hook_signature
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
from support.scheduler_fixture import RecordingProvider
from support.waits import HANG_GUARD_SECONDS


@dataclass
class FakeHookSecrets:
    values: dict[str, str] = field(default_factory=dict)
    reads: int = 0
    #: When set, a read waits for it, like the Keychain subprocess.
    gate: asyncio.Event | None = None
    #: When true, a read fails as a locked Keychain does.
    fails: bool = False

    async def get(self, schedule_id: str) -> str | None:
        self.reads += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.fails:
            raise HookSecretError("keychain_locked")
        return self.values.get(schedule_id)

    async def put(self, schedule_id: str, secret: str) -> None:
        self.values[schedule_id] = secret

    async def delete(self, schedule_id: str) -> None:
        self.values.pop(schedule_id, None)

    async def exists(self, schedule_id: str) -> bool:
        return schedule_id in self.values


@dataclass
class HookFixture:
    client: httpx.Client
    settings: Settings
    provider: RecordingProvider
    secrets: FakeHookSecrets
    schedule_id: str
    secret: str


@contextmanager
def hook_fixture(tmp_path: Path) -> Generator[HookFixture]:
    settings = Settings(data_dir=tmp_path)
    provider = RecordingProvider()
    secrets = FakeHookSecrets()
    app = create_app_with_hook_secrets(settings, provider, secrets)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    headers = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}
    test_client = cast(httpx.Client, TestClient(app, headers=headers))
    with test_client as client:
        created = client.post(
            "/v1/schedules",
            json={
                "prompt": "Check the failing build",
                "kind": "cron",
                "cron": "0 9 * * *",
                "timezone": "Europe/Helsinki",
                "approval_mode": "ask_risky",
            },
        )
        assert created.status_code == 201, created.text
        assert created.json()["hook_enabled"] is False
        schedule_id = cast(str, created.json()["id"])
        rotated = client.post(f"/v1/schedules/{schedule_id}/hook-secret")
        assert rotated.status_code == 201, rotated.text
        assert rotated.headers["cache-control"] == "no-store"
        assert rotated.json()["hook_path"] == f"/hooks/{schedule_id}"
        yield HookFixture(
            client,
            settings,
            provider,
            secrets,
            schedule_id,
            cast(str, rotated.json()["secret"]),
        )


def call_hook(
    fixture: HookFixture,
    body: bytes,
    *,
    secret: str | None = None,
    at: int | None = None,
    schedule_id: str | None = None,
    sign: bool = True,
) -> httpx.Response:
    """One hook call with no device token and no API version header."""
    timestamp = int(time.time()) if at is None else at
    headers = {"X-Max-Hook-Timestamp": str(timestamp)}
    if sign:
        headers["X-Max-Hook-Signature"] = hook_signature(
            fixture.secret if secret is None else secret, timestamp, body
        )
    saved = {name: fixture.client.headers.pop(name) for name in ("Authorization", "X-Max-API")}
    try:
        return fixture.client.post(
            f"/hooks/{schedule_id or fixture.schedule_id}", content=body, headers=headers
        )
    finally:
        fixture.client.headers.update(saved)


def wait_done(fixture: HookFixture, run_id: str) -> None:
    store = RunStore(fixture.settings.database_path)
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while time.monotonic() < deadline:
        run = store.get_run(run_id)
        if run is not None and run.status in ("done", "error"):
            assert run.status == "done", run
            return
        time.sleep(0.01)
    raise AssertionError(f"run {run_id} did not finish")
