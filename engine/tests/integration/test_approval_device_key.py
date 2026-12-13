"""Allowing needs a proof key on the deciding device once any device has one (task 279).

The fixture phone is paired and keyless. A second paired phone, or the
local Mac, holds the key that switches the rule on. With no key on any
device the old bearer allow stays: ``test_approval_api.py`` pins that in
``test_a_device_without_a_proof_key_decides_by_bearer``.
"""

import asyncio
import sqlite3
from pathlib import Path
from typing import cast

import httpx

from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.approval_fixture import (
    ApprovalFixture,
    approval_fixture,
    decision_proof,
    device_client,
    enroll_proof_key,
    sign_decision,
    start_run,
)

type JsonRow = dict[str, object]


async def _pending_approval(client: httpx.AsyncClient) -> JsonRow:
    """The one pending approval, once the fake provider has asked."""
    while True:
        rows = cast("list[JsonRow]", (await client.get("/v1/approvals?status=pending")).json())
        if rows:
            [approval] = rows
            return approval
        await asyncio.sleep(0.01)


def _device_token(tmp_path: Path, name: str) -> str:
    """A second active paired device on the fixture's database."""
    return DeviceTokenStore(Settings(data_dir=tmp_path).database_path).create_device_token(name)


def _local_token(tmp_path: Path) -> str:
    """The Mac's own local device, as the credential file creates it."""
    return DeviceTokenStore(Settings(data_dir=tmp_path).database_path).replace_local_token("Mac")


async def _refused_for_key(fixture: ApprovalFixture, approval_id: str) -> None:
    """A bearer-only allow from the keyless phone answers 403 needs_device_key."""
    refused = await fixture.client.post(
        f"/v1/approvals/{approval_id}/decision", json={"allow": True}
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"]["code"] == "needs_device_key"
    assert [row.id for row in fixture.store.list(["pending"], 10)] == [approval_id]
    assert fixture.fake.effects == []


def test_a_keyless_phone_cannot_allow_but_can_deny(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with (
            approval_fixture(tmp_path, 3) as fixture,
            device_client(fixture.app, _device_token(tmp_path, "other")) as other,
        ):
            enroll_proof_key(other, tmp_path)
            await start_run(fixture.client, "ask_risky")
            approval = str((await _pending_approval(fixture.client))["id"])
            await _refused_for_key(fixture, approval)
            denied = await fixture.client.post(
                f"/v1/approvals/{approval}/decision", json={"allow": False}
            )
            assert denied.status_code == 200, denied.text
            assert denied.json()["status"] == "denied"
            assert denied.json()["decided_credential_kind"] == "bearer"
            result, _ = await fixture.fake.results.get()
            assert result.is_error and fixture.fake.effects == []

    asyncio.run(scenario())


def test_a_proved_allow_passes_and_a_replayed_proof_is_refused(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with (
            approval_fixture(tmp_path, 3) as fixture,
            device_client(fixture.app, _device_token(tmp_path, "other")) as other,
        ):
            private, device_id = enroll_proof_key(other, tmp_path)
            await start_run(fixture.client, "ask_risky")
            first = str((await _pending_approval(other))["id"])
            proof = await decision_proof(other, private, device_id, first)
            allowed = await other.post(
                f"/v1/approvals/{first}/decision", json={"allow": True, "proof": proof}
            )
            assert allowed.status_code == 200, allowed.text
            assert allowed.json()["decided_credential_kind"] == "device_proof"
            result, _ = await fixture.fake.results.get()
            assert not result.is_error and fixture.fake.effects == ["Send reply"]

            await start_run(fixture.client, "ask_risky")
            second = str((await _pending_approval(other))["id"])
            path = f"/v1/approvals/{second}/decision"
            # The consumed challenge, re-signed over the new approval.
            nonce = _consumed_nonce(tmp_path, proof["challenge_id"])
            challenge = {"challenge_id": proof["challenge_id"], "nonce": nonce}
            for replay in (proof, sign_decision(private, device_id, second, challenge)):
                refused = await other.post(path, json={"allow": True, "proof": replay})
                assert refused.status_code == 403, refused.text
                assert refused.json()["detail"]["code"] == "needs_device_proof"
            assert [row.id for row in fixture.store.list(["pending"], 10)] == [second]
            fresh = await decision_proof(other, private, device_id, second)
            allowed = await other.post(path, json={"allow": True, "proof": fresh})
            assert allowed.status_code == 200, allowed.text

    asyncio.run(scenario())


def _consumed_nonce(tmp_path: Path, challenge_id: str) -> str:
    """The nonce of a challenge already used, read from the store."""
    with sqlite3.connect(Settings(data_dir=tmp_path).database_path) as connection:
        row = cast(
            "tuple[str, float | None] | None",
            connection.execute(
                "SELECT nonce, consumed_at FROM policy_challenges WHERE challenge_id = ?",
                (challenge_id,),
            ).fetchone(),
        )
    assert row is not None and row[1] is not None
    return row[0]


def test_the_keyless_local_mac_still_allows_by_bearer(tmp_path: Path) -> None:
    """The local token path stays: the Mac's own token can enroll a key at will."""

    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as fixture:
            enroll_proof_key(fixture.client, tmp_path)
            async with device_client(fixture.app, _local_token(tmp_path)) as mac:
                await start_run(mac, "ask_risky")
                approval = str((await _pending_approval(mac))["id"])
                allowed = await mac.post(f"/v1/approvals/{approval}/decision", json={"allow": True})
                assert allowed.status_code == 200, allowed.text
                assert allowed.json()["decided_credential_kind"] == "bearer"

    asyncio.run(scenario())


def test_a_removed_device_key_stops_counting(tmp_path: Path) -> None:
    """Removing the only keyed device restores the bearer allow."""

    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as fixture:
            async with device_client(fixture.app, _device_token(tmp_path, "other")) as other:
                _, device_id = enroll_proof_key(other, tmp_path)
                await start_run(fixture.client, "ask_risky")
                approval = str((await _pending_approval(fixture.client))["id"])
                await _refused_for_key(fixture, approval)
                removed = await other.delete(f"/v1/devices/{device_id}")
                assert removed.is_success, removed.text
            allowed = await fixture.client.post(
                f"/v1/approvals/{approval}/decision", json={"allow": True}
            )
            assert allowed.status_code == 200, allowed.text
            assert allowed.json()["decided_credential_kind"] == "bearer"

    asyncio.run(scenario())
