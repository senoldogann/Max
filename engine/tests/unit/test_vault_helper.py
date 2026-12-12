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
from pathlib import Path
from typing import get_args

import pytest
from _pytest.logging import LogCaptureFixture
from _pytest.monkeypatch import MonkeyPatch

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
    monkeypatch.setenv(VAULT_HELPER_PATH_ENV, str(_SCRIPT))
    return VaultHelper(timeout=timeout)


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


def test_missing_helper_path_is_unavailable(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(VAULT_HELPER_PATH_ENV, raising=False)

    async def scenario() -> None:
        with pytest.raises(VaultUnavailableError):
            await VaultHelper(timeout=VAULT_HELPER_TIMEOUT_SECONDS).get("acct-one")

    asyncio.run(scenario())


def test_empty_helper_path_is_unavailable(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(VAULT_HELPER_PATH_ENV, "")

    async def scenario() -> None:
        with pytest.raises(VaultUnavailableError):
            await VaultHelper(timeout=VAULT_HELPER_TIMEOUT_SECONDS).get("acct-one")

    asyncio.run(scenario())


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
