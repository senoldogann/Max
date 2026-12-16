"""Recent changes (task 545): the read-only MEMORY.md history list.

Committed rows only, newest first, paged by the ``before`` cursor. A
forgotten entry's row carries no text, a SOUL.md owner save never
shows, and the route sits behind the ``memory_changes`` feature.
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.memory.entries import Row
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.memory_history import MemoryHistoryStore

_NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def _client(tmp_path: Path) -> tuple[httpx.Client, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test phone")
    return cast(httpx.Client, TestClient(app)), {
        "X-Max-API": "3",
        "Authorization": f"Bearer {token}",
    }


def _commit(store: MemoryHistoryStore, batch: str, actor: str, rows: tuple[Row, ...]) -> None:
    store.insert_pending(
        batch, actor, rows, {row.index: None for row in rows}, (), "before", "after", _NOW
    )
    store.commit_batch(batch, _NOW)


def _seed(tmp_path: Path) -> None:
    store = MemoryHistoryStore(tmp_path / "maxd.sqlite3")
    _commit(
        store,
        "b1",
        "chat",
        (
            Row(
                index=0,
                op="add",
                key="person-ayse",
                section="People",
                section_before=None,
                before=None,
                after="Ayşe: sister, lives in İzmir.",
                source="said",
                reason=None,
            ),
        ),
    )
    _commit(
        store,
        "b2",
        "reflection",
        (
            Row(
                index=0,
                op="update",
                key="person-ayse",
                section="People",
                section_before=None,
                before="Ayşe: sister, lives in İzmir.",
                after="Ayşe: sister, lives in Ankara.",
                source="said",
                reason=None,
            ),
        ),
    )
    # A pending batch is a crash window, not a change that landed.
    store.insert_pending(
        "b3",
        "chat",
        (
            Row(
                index=0,
                op="add",
                key="pending-key",
                section="People",
                section_before=None,
                before=None,
                after="never landed",
                source="said",
                reason=None,
            ),
        ),
        {0: None},
        (),
        "before",
        "after",
        _NOW,
    )


def test_recent_changes_lists_committed_rows_newest_first(tmp_path: Path) -> None:
    client, headers = _client(tmp_path)
    with client:
        _seed(tmp_path)
        # An owner save of MEMORY.md is a change; of SOUL.md it is not.
        for file in ("memory", "soul"):
            document = client.get(f"/v1/memory/{file}", headers=headers).json()
            saved = client.put(
                f"/v1/memory/{file}",
                headers=headers,
                json={"content": document["content"] + "\n", "base_sha256": document["sha256"]},
            )
            assert saved.status_code == 200

        response = client.get("/v1/memory-changes", headers=headers)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["next_before"] is None
        changes = body["changes"]
        assert [(change["actor"], change["op"]) for change in changes] == [
            ("owner", "owner_save"),
            ("reflection", "update"),
            ("chat", "add"),
        ]
        assert changes[0]["before_text"] is None
        assert changes[0]["after_text"] is None
        assert changes[1]["before_text"] == "Ayşe: sister, lives in İzmir."
        assert changes[1]["after_text"] == "Ayşe: sister, lives in Ankara."
        assert changes[1]["section"] == "People"
        assert changes[2]["source"] == "said"
        assert "never landed" not in response.text

        version = client.get("/v1/version", headers=headers).json()
        assert "memory_changes" in version["features"]


def test_recent_changes_pages_with_the_before_cursor(tmp_path: Path) -> None:
    client, headers = _client(tmp_path)
    with client:
        _seed(tmp_path)
        first = client.get("/v1/memory-changes?limit=1", headers=headers).json()
        assert [change["op"] for change in first["changes"]] == ["update"]
        assert first["next_before"] == first["changes"][0]["id"]

        second = client.get(
            f"/v1/memory-changes?limit=1&before={first['next_before']}", headers=headers
        ).json()
        assert [change["op"] for change in second["changes"]] == ["add"]
        assert second["next_before"] is None

        assert client.get("/v1/memory-changes?limit=0", headers=headers).status_code == 422
        assert client.get("/v1/memory-changes?limit=201", headers=headers).status_code == 422
        assert client.get("/v1/memory-changes?before=0", headers=headers).status_code == 422


def test_forgotten_row_carries_no_text(tmp_path: Path) -> None:
    client, headers = _client(tmp_path)
    with client:
        store = MemoryHistoryStore(tmp_path / "maxd.sqlite3")
        _commit(
            store,
            "b1",
            "chat",
            (
                Row(
                    index=0,
                    op="add",
                    key="secret-key",
                    section="People",
                    section_before=None,
                    before=None,
                    after="a fact to forget",
                    source="said",
                    reason=None,
                ),
            ),
        )
        _commit(
            store,
            "b2",
            "chat",
            (
                Row(
                    index=0,
                    op="remove",
                    key="secret-key",
                    section="People",
                    section_before=None,
                    before="a fact to forget",
                    after=None,
                    source=None,
                    reason="forget",
                ),
            ),
        )

        response = client.get("/v1/memory-changes", headers=headers)
        assert response.status_code == 200
        assert "a fact to forget" not in response.text
        forget = response.json()["changes"][0]
        assert (forget["op"], forget["reason"]) == ("remove", "forget")
        assert forget["before_text"] is None
        assert forget["after_text"] is None


def test_recent_changes_requires_a_device(tmp_path: Path) -> None:
    client, _headers = _client(tmp_path)
    with client:
        assert client.get("/v1/memory-changes").status_code == 401


def test_memory_changes_reports_memory_passes_in_the_last_24_hours(tmp_path: Path) -> None:
    """Task 836: diagnostics counts reflection and review passes.

    Found by the unmeasured audit: no surface said whether the memory
    passes ever ran. The counts come from the runs table, grouped by
    kind and status, over the last 24 hours only.
    """
    client, headers = _client(tmp_path)
    with client:
        now = datetime.now(UTC)
        rows = [
            ("r1", "memory_reflection", "completed", now - timedelta(hours=1)),
            ("r2", "memory_reflection", "completed", now - timedelta(hours=2)),
            ("r3", "memory_reflection", "failed", now - timedelta(hours=3)),
            ("r4", "memory_review", "completed", now - timedelta(hours=4)),
            ("r5", "memory_review", "completed", now - timedelta(hours=25)),
            ("r6", "chat", "completed", now - timedelta(hours=1)),
        ]
        with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
            connection.executemany(
                "INSERT INTO runs (id, conversation_id, status, created_at, kind)"
                " VALUES (?, NULL, ?, ?, ?)",
                [
                    (row_id, status, created.isoformat(), kind)
                    for row_id, kind, status, created in rows
                ],
            )

        response = client.get("/v1/memory-changes", headers=headers)
        assert response.status_code == 200
        assert response.json()["passes_last_24h"] == [
            {"kind": "memory_reflection", "status": "completed", "count": 2},
            {"kind": "memory_reflection", "status": "failed", "count": 1},
            {"kind": "memory_review", "status": "completed", "count": 1},
        ]
