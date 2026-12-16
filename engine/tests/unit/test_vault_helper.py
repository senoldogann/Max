"""The real vault helper client against a stand-in helper binary.

The fake binary (``tests/support/fake_vault_helper_bin.py``) speaks
the protocol over a real subprocess, so these tests cover the wire:
one JSON object on stdin, one JSON object on stdout, the 10 s
timeout, non-zero exits and malformed replies — plus the promise
that no value ever reaches a log line. The client is async, so each
test runs its scenario on the event loop.
"""

import asyncio
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Never, get_args

import pytest
from _pytest.logging import LogCaptureFixture
from _pytest.monkeypatch import MonkeyPatch

from maxd.store import initialize_database
from maxd.vault.errors import (
    VaultInvalidRequestError,
    VaultNotFoundError,
    VaultUnavailableError,
    VaultUnsupportedVersionError,
)
from maxd.vault.helper import VaultHelper
from maxd.vault.protocol import (
    VAULT_BLOB_MAX_BYTES,
    VAULT_ERROR_CODES,
    VAULT_HELPER_PATH_ENV,
    VAULT_HELPER_TIMEOUT_SECONDS,
    VaultErrorCode,
)
from maxd.vault.store import VaultStore

_SCRIPT = Path(__file__).parent.parent / "support" / "fake_vault_helper_bin.py"
_BLOB = '{"password": "hunter2"}'
_CANARY = "canary-9f2e7d1a-never-log-this-value"


def _helper(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
    mode: str,
    *,
    timeout: float,
) -> VaultHelper:
    monkeypatch.setenv("VAULT_TEST_HELPER_MODE", mode)
    monkeypatch.setenv("VAULT_TEST_HELPER_STATE", str(tmp_path / "state.json"))

    async def start() -> asyncio.subprocess.Process:
        return await asyncio.create_subprocess_exec(
            str(_SCRIPT),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

    return VaultHelper(timeout=timeout, start=start)


def test_round_trip_put_get_list_delete(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    helper = _helper(monkeypatch, tmp_path, "store", timeout=VAULT_HELPER_TIMEOUT_SECONDS)

    async def scenario() -> None:
        await helper.put("acct-one", _BLOB)
        await helper.put("acct-two", '{"password": "other"}')
        assert await helper.get("acct-one") == _BLOB
        assert await helper.list() == ["acct-one", "acct-two"]
        await helper.put("acct-one", '{"password": "changed"}')
        assert await helper.get("acct-one") == '{"password": "changed"}'
        await helper.delete("acct-one")
        await helper.delete("acct-one")
        assert await helper.list() == ["acct-two"]

    asyncio.run(scenario())


def test_get_missing_account_is_not_found(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    helper = _helper(monkeypatch, tmp_path, "store", timeout=VAULT_HELPER_TIMEOUT_SECONDS)

    async def scenario() -> None:
        with pytest.raises(VaultNotFoundError):
            await helper.get("no-such-account")

    asyncio.run(scenario())


def test_put_rejects_an_oversize_blob(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    helper = _helper(monkeypatch, tmp_path, "store", timeout=VAULT_HELPER_TIMEOUT_SECONDS)

    async def scenario() -> None:
        big = '{"password": "' + "x" * VAULT_BLOB_MAX_BYTES + '"}'
        with pytest.raises(VaultInvalidRequestError):
            await helper.put("acct-big", big)

    asyncio.run(scenario())


def test_put_rejects_a_non_json_blob(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    helper = _helper(monkeypatch, tmp_path, "store", timeout=VAULT_HELPER_TIMEOUT_SECONDS)

    async def scenario() -> None:
        with pytest.raises(VaultInvalidRequestError):
            await helper.put("acct-bad", "not json")

    asyncio.run(scenario())


@pytest.mark.parametrize("configured", [None, "", "/unverified-vault-helper", "vault-helper"])
def test_unverified_environment_never_starts_a_helper(
    monkeypatch: MonkeyPatch, configured: str | None
) -> None:
    """Task 309: an ambient path cannot authorize foreground or startup vault operations."""
    if configured is None:
        monkeypatch.delenv(VAULT_HELPER_PATH_ENV, raising=False)
    else:
        monkeypatch.setenv(VAULT_HELPER_PATH_ENV, configured)

    async def forbidden(*_args: object, **_kwargs: object) -> Never:
        pytest.fail("the engine tried to start an unverified vault helper")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", forbidden)
    helper = VaultHelper(timeout=VAULT_HELPER_TIMEOUT_SECONDS)

    async def scenario() -> None:
        with pytest.raises(VaultUnavailableError):
            await helper.get("fixture-account")
        with pytest.raises(VaultUnavailableError):
            await helper.put("fixture-account", "{}")
        with pytest.raises(VaultUnavailableError):
            await helper.delete("fixture-account")
        with pytest.raises(VaultUnavailableError):
            await helper.list()

    asyncio.run(scenario())


def test_startup_reconcile_keeps_the_journal_without_a_verified_helper(
    monkeypatch: MonkeyPatch, tmp_path: Path
) -> None:
    """Task 309: startup must not start a helper from the ambient environment."""
    database = tmp_path / "vault.db"
    initialize_database(database)
    entry_id = "vault_00000000000000000000000000000000"
    account = "vault_acct_00000000000000000000000000000000"
    now = "2026-01-01T00:00:00+00:00"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO vault_entries (id, kind, label, host, source, keychain_account,"
            " created_at, updated_at) VALUES (?, 'password', 'fixture', 'example.invalid',"
            " 'owner', ?, ?, ?)",
            (entry_id, account, now, now),
        )
        connection.execute(
            "INSERT INTO vault_pending_ops (account, op, created_at) VALUES (?, ?, ?)",
            (account, "delete", now),
        )
    monkeypatch.setenv(VAULT_HELPER_PATH_ENV, "/unverified-vault-helper")

    async def forbidden(*_args: object, **_kwargs: object) -> Never:
        pytest.fail("startup tried to start an unverified vault helper")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", forbidden)
    vault = VaultStore(database, VaultHelper(timeout=VAULT_HELPER_TIMEOUT_SECONDS))
    asyncio.run(vault.reconcile())

    with closing(sqlite3.connect(database)) as connection:
        journal = connection.execute("SELECT account, op FROM vault_pending_ops").fetchall()
        entries = connection.execute("SELECT id FROM vault_entries").fetchall()
    assert journal == [(account, "delete")]
    assert entries == [(entry_id,)]


def test_helper_timeout_is_unavailable(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    helper = _helper(monkeypatch, tmp_path, "sleep", timeout=0.2)

    async def scenario() -> None:
        with pytest.raises(VaultUnavailableError):
            await helper.get("acct-one")

    asyncio.run(scenario())


def test_nonzero_exit_is_unavailable(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    helper = _helper(monkeypatch, tmp_path, "exit3", timeout=VAULT_HELPER_TIMEOUT_SECONDS)

    async def scenario() -> None:
        with pytest.raises(VaultUnavailableError):
            await helper.get("acct-one")

    asyncio.run(scenario())


def test_malformed_reply_is_unavailable(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    helper = _helper(monkeypatch, tmp_path, "garbage", timeout=VAULT_HELPER_TIMEOUT_SECONDS)

    async def scenario() -> None:
        with pytest.raises(VaultUnavailableError):
            await helper.get("acct-one")

    asyncio.run(scenario())


def test_unsupported_version_maps_to_a_typed_error(
    monkeypatch: MonkeyPatch, tmp_path: Path
) -> None:
    helper = _helper(monkeypatch, tmp_path, "unsupported", timeout=VAULT_HELPER_TIMEOUT_SECONDS)

    async def scenario() -> None:
        with pytest.raises(VaultUnsupportedVersionError):
            await helper.get("acct-one")

    asyncio.run(scenario())


def test_error_codes_derive_from_the_literal() -> None:
    assert set(VAULT_ERROR_CODES) == set(get_args(VaultErrorCode))


def test_canary_value_never_reaches_any_log_line(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
    caplog: LogCaptureFixture,
) -> None:
    # The fake binary echoes the raw request (canary included) to
    # stderr; the client must log only stderr's byte count, never
    # its text — so the canary must appear in no captured record.
    helper = _helper(monkeypatch, tmp_path, "echo_stderr", timeout=VAULT_HELPER_TIMEOUT_SECONDS)
    blob = '{"password": "' + _CANARY + '"}'

    async def scenario() -> None:
        await helper.put("acct-canary", blob)
        assert await helper.get("acct-canary") == blob

    with caplog.at_level(logging.DEBUG, logger="maxd.vault.helper"):
        asyncio.run(scenario())
    assert caplog.records, "expected the helper to log at DEBUG"
    for record in caplog.records:
        assert _CANARY not in record.getMessage()
    assert _CANARY not in caplog.text
