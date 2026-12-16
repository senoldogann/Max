"""Approving is bearer-only, even when devices hold proof keys (task 717).

The owner decided on 2026-12-16 that every Allow is decided by the
paired device's bearer token, with no Face ID or Touch ID prompt.
A proof sent with an allow is ignored and never consumed. Every other
proof use stays: a site rule (test_site_rule.py) and mode loosening.
"""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import cast

import httpx

from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.approval_fixture import (
    approval_fixture,
    decision_proof,
    device_client,
    enroll_proof_key,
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


def _challenge_consumed(tmp_path: Path, challenge_id: str) -> bool:
    with closing(sqlite3.connect(Settings(data_dir=tmp_path).database_path)) as connection:
        row = connection.execute(
            "SELECT consumed_at FROM policy_challenges WHERE challenge_id = ?", (challenge_id,)
        ).fetchone()
    assert row is not None
    return row[0] is not None


def test_a_keyless_phone_allows_by_bearer_while_another_device_has_a_key(
    tmp_path: Path,
) -> None:
    """Found in review of task 279: the keyless paired phone now allows."""

    async def scenario() -> None:
        async with (
            approval_fixture(tmp_path, 3) as fixture,
            device_client(fixture.app, _device_token(tmp_path, "other")) as other,
        ):
            enroll_proof_key(other, tmp_path)
            await start_run(fixture.client, "ask_risky")
            approval = str((await _pending_approval(fixture.client))["id"])
            allowed = await fixture.client.post(
                f"/v1/approvals/{approval}/decision", json={"allow": True}
            )
            assert allowed.status_code == 200, allowed.text
            assert allowed.json()["decided_credential_kind"] == "bearer"
            result, _ = await fixture.fake.results.get()
            assert not result.is_error and fixture.fake.effects == ["Send reply"]

    asyncio.run(scenario())


def test_a_device_with_a_key_allows_without_proof_and_its_proof_is_not_consumed(
    tmp_path: Path,
) -> None:
    """Found in task 717: a keyed device's allow used to demand a proof."""

    async def scenario() -> None:
        async with (
            approval_fixture(tmp_path, 3) as fixture,
            device_client(fixture.app, _device_token(tmp_path, "other")) as other,
        ):
            private, device_id = enroll_proof_key(other, tmp_path)
            await start_run(fixture.client, "ask_risky")
            approval = str((await _pending_approval(other))["id"])
            proof = await decision_proof(other, private, device_id, approval)
            allowed = await other.post(
                f"/v1/approvals/{approval}/decision", json={"allow": True, "proof": proof}
            )
            assert allowed.status_code == 200, allowed.text
            assert allowed.json()["decided_credential_kind"] == "bearer"
            assert not _challenge_consumed(tmp_path, proof["challenge_id"])

            await start_run(fixture.client, "ask_risky")
            second = str((await _pending_approval(other))["id"])
            again = await other.post(f"/v1/approvals/{second}/decision", json={"allow": True})
            assert again.status_code == 200, again.text
            assert again.json()["decided_credential_kind"] == "bearer"

    asyncio.run(scenario())


def test_a_proof_sent_with_a_deny_is_ignored_too(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with (
            approval_fixture(tmp_path, 3) as fixture,
            device_client(fixture.app, _device_token(tmp_path, "other")) as other,
        ):
            private, device_id = enroll_proof_key(other, tmp_path)
            await start_run(fixture.client, "ask_risky")
            approval = str((await _pending_approval(other))["id"])
            proof = await decision_proof(other, private, device_id, approval)
            denied = await other.post(
                f"/v1/approvals/{approval}/decision", json={"allow": False, "proof": proof}
            )
            assert denied.status_code == 200, denied.text
            assert denied.json()["decided_credential_kind"] == "bearer"
            assert not _challenge_consumed(tmp_path, proof["challenge_id"])
            result, _ = await fixture.fake.results.get()
            assert result.is_error and fixture.fake.effects == []

    asyncio.run(scenario())


def test_the_keyless_local_mac_still_allows_by_bearer(tmp_path: Path) -> None:
    """The local token path stays: the Mac's own token allows by bearer."""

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


def test_a_mode_loosening_still_needs_its_proof(tmp_path: Path) -> None:
    """Approvals changed; the other loosening proofs did not (task 717)."""

    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as fixture:
            created = await fixture.client.post("/v1/conversations", json={})
            path = "/v1/conversations/" + str(created.json()["id"])
            tightened = await fixture.client.patch(path, json={"approval_mode": "ask_risky"})
            assert tightened.is_success, tightened.text
            enroll_proof_key(fixture.client, tmp_path)
            refused = await fixture.client.patch(path, json={"approval_mode": "full_auto"})
            assert refused.status_code == 403, refused.text
            assert refused.json()["detail"]["code"] == "needs_device_proof"

    asyncio.run(scenario())
