"""Owner edits use snapshots and never replace a newer file blindly."""

import logging
import os
from hashlib import sha256
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.settings import Settings
from maxd.store import DeviceTokenStore


def _client(tmp_path: Path) -> tuple[httpx.Client, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    return cast(httpx.Client, TestClient(app)), {
        "X-Max-API": str(API_VERSION),
        "Authorization": f"Bearer {token}",
    }


def test_memory_document_reads_and_saves_exact_utf8_bytes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client, headers = _client(tmp_path)
    path = "/v1/memory/memory"
    with client:
        before = client.get(path, headers=headers)
        assert before.status_code == 200
        assert before.headers["cache-control"] == "no-store"
        assert before.json()["budget_bytes"] == 16 * 1024
        assert isinstance(before.json()["updated_at"], str)
        with caplog.at_level(logging.INFO, logger="maxd.api.memory"):
            response = client.put(
                path,
                headers=headers,
                json={"content": "çay", "base_sha256": before.json()["sha256"]},
            )
        assert response.status_code == 200
        assert response.json()["content"] == "çay\n"
        assert response.json()["bytes"] == len("çay\n".encode())
        assert response.json()["sha256"] == sha256("çay\n".encode()).hexdigest()
        assert (tmp_path / "MEMORY.md").read_bytes() == "çay\n".encode()
        record = next(
            record for record in caplog.records if record.message == "owner_memory_edited"
        )
        assert vars(record)["file"] == "memory"
        assert vars(record)["bytes"] == len("çay\n".encode())
        assert "çay" not in repr(vars(record))


def test_memory_edit_conflict_has_current_digest_not_private_text(tmp_path: Path) -> None:
    client, headers = _client(tmp_path)
    path = "/v1/memory/memory"
    with client:
        digest = client.get(path, headers=headers).json()["sha256"]
        (tmp_path / "MEMORY.md").write_text("new private fact\n", encoding="utf-8")
        conflict = client.put(path, headers=headers, json={"content": "", "base_sha256": digest})
        assert conflict.status_code == 409
        assert conflict.json()["detail"]["sha256"] == sha256(b"new private fact\n").hexdigest()
        assert "new private fact" not in conflict.text
        assert (tmp_path / "MEMORY.md").read_bytes() == b"new private fact\n"


def test_memory_edit_requires_device_and_bounds_utf8_size(tmp_path: Path) -> None:
    client, headers = _client(tmp_path)
    path = "/v1/memory/memory"
    with client:
        assert client.get(path).status_code == 401
        before = client.get(path, headers=headers).json()
        edit = {"content": "ø" * (32 * 1024 + 1), "base_sha256": before["sha256"]}
        assert client.put(path, json=edit).status_code == 401
        assert client.put(path, json=edit, headers=headers).status_code == 413
        assert client.get(path, headers=headers).json() == before
        assert client.get("/v1/memory/arbitrary", headers=headers).status_code == 422


def test_soul_cannot_be_emptied_but_memory_can(tmp_path: Path) -> None:
    client, headers = _client(tmp_path)
    with client:
        soul = client.get("/v1/memory/soul", headers=headers).json()
        assert soul["budget_bytes"] is None
        empty_soul = {"content": " \n\t", "base_sha256": soul["sha256"]}
        assert client.put("/v1/memory/soul", json=empty_soul, headers=headers).status_code == 422
        soul_edit = {"content": "Use plain words.", "base_sha256": soul["sha256"]}
        assert client.put("/v1/memory/soul", json=soul_edit, headers=headers).status_code == 200
        memory = client.get("/v1/memory/memory", headers=headers).json()
        empty_memory = {"content": "", "base_sha256": memory["sha256"]}
        saved = client.put("/v1/memory/memory", json=empty_memory, headers=headers)
        assert saved.status_code == 200 and saved.json()["bytes"] == 0


def test_file_changed_while_staging_save_is_not_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers = _client(tmp_path)
    path = "/v1/memory/memory"
    target = tmp_path / "MEMORY.md"
    fsync = os.fsync

    def change_file_after_staging(descriptor: int) -> None:
        fsync(descriptor)
        _ = target.write_bytes(b"edited outside Max\n")

    with client:
        before = client.get(path, headers=headers).json()
        monkeypatch.setattr(os, "fsync", change_file_after_staging)
        result = client.put(
            path, headers=headers, json={"content": "my draft", "base_sha256": before["sha256"]}
        )
        assert result.status_code == 409
        assert target.read_bytes() == b"edited outside Max\n"
        assert not list(tmp_path.glob(".MEMORY.md.*.tmp"))


def test_identity_document_reads_saves_and_cannot_be_emptied(tmp_path: Path) -> None:
    """Task 540: IDENTITY.md rides the same document route as soul and memory."""
    client, headers = _client(tmp_path)
    with client:
        identity = client.get("/v1/memory/identity", headers=headers)
        assert identity.status_code == 200
        body = identity.json()
        assert body["file"] == "identity"
        assert body["budget_bytes"] is None
        assert "- **Name:** Max" in body["content"]
        empty = {"content": " \n", "base_sha256": body["sha256"]}
        assert client.put("/v1/memory/identity", json=empty, headers=headers).status_code == 422
        edit = {"content": "# IDENTITY.md\n\n- **Name:** Pax\n", "base_sha256": body["sha256"]}
        saved = client.put("/v1/memory/identity", json=edit, headers=headers)
        assert saved.status_code == 200
        assert saved.json()["content"] == edit["content"]
        assert (tmp_path / "IDENTITY.md").read_text(encoding="utf-8") == edit["content"]


def test_identity_over_8_kb_is_refused_and_the_file_kept(tmp_path: Path) -> None:
    """Found by review-423: the document route took an IDENTITY.md up to the
    64 KB every file has; over its own 8 KB cap it answers 413, unchanged."""
    client, headers = _client(tmp_path)
    with client:
        body = client.get("/v1/memory/identity", headers=headers).json()
        edit = {"content": "- **Name:** Pax\n" + "x" * 8 * 1024, "base_sha256": body["sha256"]}
        refused = client.put("/v1/memory/identity", json=edit, headers=headers)
        assert refused.status_code == 413
        assert "IDENTITY.md must be at most 8 KB" in refused.text
        assert (tmp_path / "IDENTITY.md").read_text(encoding="utf-8") == body["content"]
        fits = {"content": "- **Name:** Pax\n" + "x" * 1024, "base_sha256": body["sha256"]}
        assert client.put("/v1/memory/identity", json=fits, headers=headers).status_code == 200
