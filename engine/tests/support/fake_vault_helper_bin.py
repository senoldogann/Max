#!/usr/bin/env python3
"""A stand-in vault helper binary for the helper client tests.

Reads one JSON object from stdin and writes one JSON object to stdout,
following ``maxd.vault.protocol``. Behaviour comes from the
``VAULT_TEST_HELPER_MODE`` environment variable:

``store`` — protocol semantics backed by the JSON file named by
``VAULT_TEST_HELPER_STATE`` (an account-to-blob dict; missing file
means empty). ``echo_stderr`` — like ``store``, but also writes the
raw request line to stderr, so tests can prove the client never logs
stderr text. ``sleep`` — sleeps, for the timeout test. ``exit3`` —
exits 3 with no reply. ``garbage`` — prints non-JSON and exits 0.
``unsupported`` — always answers ``unsupported_version``.

Tests only; never shipped.
"""

import json
import os
import sys
import time
from typing import cast

MAX_BLOB_BYTES = 64 * 1024


def _load_state(path: str) -> dict[str, str]:
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as handle:
        data: object = json.load(handle)
    return cast(dict[str, str], data) if isinstance(data, dict) else {}


def _save_state(path: str, state: dict[str, str]) -> None:
    if not path:
        return
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(state, handle)


def _error(code: str) -> dict[str, object]:
    return {"v": 1, "ok": False, "error": code, "osstatus": None}


def _serve(request: object, state: dict[str, str]) -> dict[str, object]:
    if not isinstance(request, dict):
        return _error("invalid_request")
    body = cast(dict[str, object], request)
    if body.get("v") != 1:
        return _error("unsupported_version")
    op = body.get("op")
    account = body.get("account")
    if op == "list":
        return {"v": 1, "ok": True, "accounts": sorted(state)}
    if op not in ("get", "put", "delete") or not isinstance(account, str):
        return _error("invalid_request")
    if op == "get":
        if account not in state:
            return _error("not_found")
        return {"v": 1, "ok": True, "blob": state[account]}
    if op == "delete":
        state.pop(account, None)
        return {"v": 1, "ok": True}
    blob = body.get("blob")
    if not isinstance(blob, str) or len(blob.encode("utf-8")) > MAX_BLOB_BYTES:
        return _error("invalid_request")
    try:
        parsed = json.loads(blob)
    except ValueError:
        return _error("invalid_request")
    if not isinstance(parsed, dict):
        return _error("invalid_request")
    state[account] = blob
    return {"v": 1, "ok": True}


def main() -> int:
    mode = os.environ.get("VAULT_TEST_HELPER_MODE", "store")
    if mode == "sleep":
        time.sleep(30)
        return 0
    if mode == "exit3":
        return 3
    if mode == "garbage":
        print("not json", flush=True)
        return 0
    if mode == "unsupported":
        print(json.dumps(_error("unsupported_version")), flush=True)
        return 0
    line = sys.stdin.readline()
    if mode == "echo_stderr":
        sys.stderr.write(line)
        sys.stderr.flush()
    try:
        request = json.loads(line)
    except ValueError:
        print(json.dumps(_error("invalid_request")), flush=True)
        return 0
    state_path = os.environ.get("VAULT_TEST_HELPER_STATE", "")
    state = _load_state(state_path)
    reply = _serve(request, state)
    _save_state(state_path, state)
    print(json.dumps(reply), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
