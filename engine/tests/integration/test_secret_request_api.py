"""Secret cards against the authenticated app and a fake vault seam.

The canary value is planted through the real save route and then
grepped for everywhere it must never be: the database file, the run
events, the messages, the logs, the push payload and every answer.
It may exist only inside the seam call the fake vault recorded.
"""

import asyncio
import logging
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from maxd.notify.payloads import secret_payload
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.secret_requests import SecretRequestStore
from support.approval_fixture import enroll_proof_key, start_run
from support.secret_fixture import (
    ENTRY_REF,
    FakeVault,
    pending_secret,
    save_proof,
    secret_fixture,
)

CANARY = "canary-secret-576-value"


def _assert_canary_nowhere(tmp_path: Path, *texts: str) -> None:
    for text in texts:
        assert CANARY not in text
    for path in tmp_path.rglob("*"):
        if path.is_file() and "profile" not in path.parts:
            assert CANARY.encode() not in path.read_bytes(), path


def test_save_reaches_only_the_vault_seam(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> tuple[FakeVault, SecretRequestStore, str, str, str]:
        async with secret_fixture(tmp_path) as (client, fake, vault, store, _tasks, _app):
            path, run_id = await start_run(client, "ask_risky")
            pending = await pending_secret(client)
            assert pending["site"] == "example.com"
            assert pending["kind"] == "password"
            assert pending["status"] == "pending"

            saved = await client.post(
                f"/v1/secret-requests/{pending['id']}/save", json={"value": CANARY}
            )
            assert saved.status_code == 200, saved.text
            assert saved.json()["status"] == "saved"
            assert saved.json()["entry_ref"] == ENTRY_REF

            result = await fake.results.get()
            assert ENTRY_REF in result
            messages = await client.get(path + "/messages")
            events = await client.get(f"/v1/runs/{run_id}/events")
            assert "event: secret_requested" in events.text
            assert "event: secret_resolved" in events.text
            return vault, store, result, saved.text, messages.text + events.text

    with caplog.at_level(logging.DEBUG):
        vault, store, result, saved_text, transcript = asyncio.run(scenario())

    # The seam, and only the seam, received the value.
    assert [save.value for save in vault.saves] == [CANARY]
    assert vault.saves[0].site == "example.com"
    _assert_canary_nowhere(
        tmp_path,
        result,
        saved_text,
        transcript,
        caplog.text,
        str(secret_payload("request-1", "example.com")),
    )
    [row] = store.list(["saved"], 10)
    assert row.entry_ref == ENTRY_REF
    assert row.decided_credential_kind == "bearer"


def test_cancel_wakes_the_run_without_a_save(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with secret_fixture(tmp_path) as (client, fake, vault, store, _tasks, _app):
            await start_run(client, "ask_risky")
            pending = await pending_secret(client)
            cancelled = await client.post(f"/v1/secret-requests/{pending['id']}/cancel")
            assert cancelled.status_code == 200, cancelled.text
            assert cancelled.json()["status"] == "cancelled"
            result = await fake.results.get()
            assert "cancelled" in result
            again = await client.post(f"/v1/secret-requests/{pending['id']}/cancel")
            assert again.status_code == 409
        assert vault.saves == []
        [row] = store.list(["cancelled"], 10)
        assert row.entry_ref is None

    asyncio.run(scenario())


def test_timeout_expires_the_card(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with secret_fixture(tmp_path, timeout=0.02) as (client, fake, vault, store, _t, _a):
            await start_run(client, "ask_risky")
            result = await fake.results.get()
            assert "expired" in result
            listed = await client.get("/v1/secret-requests")
            assert listed.json() == []
        assert vault.saves == []
        [row] = store.list(["expired"], 10)
        assert row.status == "expired"

    asyncio.run(scenario())


@pytest.mark.parametrize("stop", ["one", "all"])
def test_stopping_the_run_expires_the_card(tmp_path: Path, stop: str) -> None:
    async def scenario() -> None:
        async with secret_fixture(tmp_path) as (client, _fake, vault, store, tasks, _app):
            _path, run_id = await start_run(client, "ask_risky")
            await pending_secret(client)
            stopped = await client.post(
                "/v1/runs/stop" if stop == "all" else f"/v1/runs/{run_id}/stop"
            )
            assert stopped.status_code in (200, 204), stopped.text
            await asyncio.gather(*tasks, return_exceptions=True)
            listed = await client.get("/v1/secret-requests")
            assert listed.json() == []
            events = RunStore(Settings(data_dir=tmp_path).database_path).list_events(run_id, 0)
            assert "secret_resolved" in [row.type for row in events]
        assert vault.saves == []
        [row] = store.list(["expired"], 10)
        assert row.status == "expired"

    asyncio.run(scenario())


def test_a_save_needs_the_saving_devices_proof(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with secret_fixture(tmp_path) as (client, fake, vault, _store, _tasks, _app):
            await start_run(client, "ask_risky")
            pending = await pending_secret(client)
            request_id = str(pending["id"])
            private, device_id = enroll_proof_key(client, tmp_path)

            # No proof from a device with a key: refused, nothing stored.
            refused = await client.post(
                f"/v1/secret-requests/{request_id}/save", json={"value": CANARY}
            )
            assert refused.status_code == 403, refused.text
            assert refused.json()["detail"]["code"] == "needs_device_proof"

            # A signature from another device's key: refused the same way.
            other = ec.generate_private_key(ec.SECP256R1())
            wrong = await save_proof(client, other, device_id, request_id)
            refused = await client.post(
                f"/v1/secret-requests/{request_id}/save",
                json={"value": CANARY, "proof": wrong},
            )
            assert refused.status_code == 403, refused.text
            assert vault.saves == []

            # The saving device's own signature over this card: saved.
            proof = await save_proof(client, private, device_id, request_id)
            saved = await client.post(
                f"/v1/secret-requests/{request_id}/save",
                json={"value": CANARY, "proof": proof},
            )
            assert saved.status_code == 200, saved.text
            assert saved.json()["decided_credential_kind"] == "device_proof"
            result = await fake.results.get()
            assert ENTRY_REF in result
        assert [save.value for save in vault.saves] == [CANARY]
        _assert_canary_nowhere(tmp_path, result, saved.text)

    asyncio.run(scenario())


def test_vault_unavailable_keeps_the_card_pending(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with secret_fixture(tmp_path, vault_unavailable=True) as (
            client,
            fake,
            _vault,
            _store,
            _tasks,
            _app,
        ):
            await start_run(client, "ask_risky")
            pending = await pending_secret(client)
            refused = await client.post(
                f"/v1/secret-requests/{pending['id']}/save", json={"value": CANARY}
            )
            assert refused.status_code == 503, refused.text
            assert refused.json()["detail"]["code"] == "vault_unavailable"
            assert CANARY not in refused.text
            # Still pending: the owner can cancel instead.
            cancelled = await client.post(f"/v1/secret-requests/{pending['id']}/cancel")
            assert cancelled.status_code == 200, cancelled.text
            result = await fake.results.get()
            assert "cancelled" in result
        _assert_canary_nowhere(tmp_path, result)

    asyncio.run(scenario())


def test_an_invalid_save_never_echoes_the_value(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with secret_fixture(tmp_path) as (client, _fake, vault, _store, _tasks, _app):
            await start_run(client, "ask_risky")
            pending = await pending_secret(client)
            too_long = CANARY + "x" * 5000
            refused = await client.post(
                f"/v1/secret-requests/{pending['id']}/save", json={"value": too_long}
            )
            assert refused.status_code in (413, 422), refused.text
            assert CANARY not in refused.text
            malformed = await client.post(
                f"/v1/secret-requests/{pending['id']}/save",
                content=b'{"value": "' + CANARY.encode() + b'", "proof": 7}',
                headers={"Content-Type": "application/json"},
            )
            assert malformed.status_code == 422, malformed.text
            assert CANARY not in malformed.text
            await client.post(f"/v1/secret-requests/{pending['id']}/cancel")
        assert vault.saves == []

    asyncio.run(scenario())


def test_the_table_has_no_value_column(tmp_path: Path) -> None:
    from maxd.store import initialize_database

    database_path = Settings(data_dir=tmp_path).database_path
    initialize_database(database_path)
    with closing(sqlite3.connect(database_path)) as connection:
        columns = [row[1] for row in connection.execute("PRAGMA table_info(secret_requests)")]
    assert "value" not in columns
    assert "entry_ref" in columns
