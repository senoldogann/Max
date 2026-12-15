"""The rejected-attempt budget holds under concurrency and Keychain failures.

Found in review-511-r2 finding 1: the budget was only peeked before the
awaited secret read and recorded after it, so bad signatures sent at once
all passed the peek and each spawned a Keychain read, and a failed read
(503) was never counted at all.
"""

import asyncio
import time
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.types import ASGIApp

from maxd.schedules.hooks import HOOK_REJECTED_LIMIT, hook_signature
from maxd.schedules.models import ScheduleOut
from maxd.store.goals import ScheduleStore
from support.hook_fixture import HookFixture, call_hook, hook_fixture, wait_done
from support.waits import HANG_GUARD_SECONDS

FLOOD = 300


async def _flood(fixture: HookFixture, app: ASGIApp) -> list[int]:
    """FLOOD bad signatures at once, the secret reads held until every call
    is either reading or answered, so none can finish before the others start."""
    gate = asyncio.Event()
    fixture.secrets.gate = gate
    timestamp = int(time.time())
    headers = {
        "X-Max-Hook-Timestamp": str(timestamp),
        "X-Max-Hook-Signature": hook_signature("wrong-secret", timestamp, b"x"),
    }
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        url = f"/hooks/{fixture.schedule_id}"
        calls = [
            asyncio.create_task(client.post(url, content=b"x", headers=headers))
            for _ in range(FLOOD)
        ]
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while fixture.secrets.reads + sum(call.done() for call in calls) < FLOOD:
                await asyncio.sleep(0)
        gate.set()
        return [response.status_code for response in await asyncio.gather(*calls)]


def test_concurrent_bad_signatures_turn_to_429_after_the_budget(tmp_path: Path) -> None:
    """review-511-r2 finding 1: 300 bad signatures at once answered 401 to all 300 and read
    the secret 300 times; the budget now counts each one before its read."""
    with hook_fixture(tmp_path) as fixture:
        client = cast(TestClient, fixture.client)
        portal = client.portal
        assert portal is not None
        statuses = portal.call(_flood, fixture, client.app)
        assert statuses.count(401) == HOOK_REJECTED_LIMIT
        assert statuses.count(429) == FLOOD - HOOK_REJECTED_LIMIT
        assert fixture.secrets.reads <= HOOK_REJECTED_LIMIT


def test_failed_keychain_reads_spend_the_budget(tmp_path: Path) -> None:
    """review-511-r2 finding 1: a 503 from the Keychain was not counted, so while the
    Keychain failed every call spawned another read."""
    with hook_fixture(tmp_path) as fixture:
        fixture.secrets.fails = True
        failed = [call_hook(fixture, b"x") for _ in range(HOOK_REJECTED_LIMIT)]
        assert {response.status_code for response in failed} == {503}
        assert call_hook(fixture, b"x").status_code == 429
        assert fixture.secrets.reads == HOOK_REJECTED_LIMIT


def test_a_flood_of_unknown_ids_does_not_lock_out_a_real_schedule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-525-r2 finding 4: invented ids at ~167/s filled the 10,000-id cap, and at
    the cap the schedule's own id was refused with 429 exactly like an invented one.
    The cap is lowered here so the flood is short; the route reads it when it starts."""
    cap = 500
    monkeypatch.setattr("maxd.api.hooks.HOOK_LIMITER_MAX_IDS", cap)
    with hook_fixture(tmp_path) as fixture:
        at = int(time.time())
        for index in range(cap):
            assert call_hook(fixture, b"x", schedule_id=f"{index:032x}", at=at).status_code == 401
        assert call_hook(fixture, b"x", schedule_id="f" * 32, at=at).status_code == 429
        admitted = call_hook(fixture, b"real event", at=at)
        assert admitted.status_code == 202, admitted.text
        wait_done(fixture, cast(str, admitted.json()["run_id"]))


def test_a_throttled_call_does_not_read_the_schedule_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-624 finding 4: every call looked its schedule up before the budget, so
    the cheap 429 path opened an SQLite connection too. Only a new id refused at a
    full limiter needs to know whether it is real."""
    reads: list[str] = []
    real_get = ScheduleStore.get

    def counting_get(store: ScheduleStore, schedule_id: str) -> ScheduleOut | None:
        reads.append(schedule_id)
        return real_get(store, schedule_id)

    monkeypatch.setattr(ScheduleStore, "get", counting_get)
    with hook_fixture(tmp_path) as fixture:
        for _ in range(HOOK_REJECTED_LIMIT):
            assert call_hook(fixture, b"x", secret="wrong-secret").status_code == 401
        reads.clear()
        assert call_hook(fixture, b"x", secret="wrong-secret").status_code == 429
        assert reads == []


def test_accepted_calls_give_their_place_back(tmp_path: Path) -> None:
    """review-511-r2 finding 1: the place is taken before the read, so a real caller
    must get it back, or its own accepted calls would lock it out."""
    with hook_fixture(tmp_path) as fixture:
        base = int(time.time())
        for offset in range(HOOK_REJECTED_LIMIT + 1):
            response = call_hook(fixture, b"", at=base - offset)
            # Past the accepted-rate limit the answer is 429 from that
            # limiter; what matters is that it never reads as rejected.
            assert response.status_code in (202, 429), response.text
        assert call_hook(fixture, b"x", secret="wrong-secret").status_code == 401
