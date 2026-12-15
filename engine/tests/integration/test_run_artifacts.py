"""Task 452: paired devices can read only published files from the requested run."""

import asyncio
import errno
import os
import time
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from typing import cast
from urllib.parse import quote

import httpx
import pytest
from fastapi.testclient import TestClient
from playwright.async_api import Download, Page
from starlette.concurrency import run_in_threadpool

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.run_artifacts import _Transfer  # pyright: ignore[reportPrivateUsage]
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.files_logic import MAX_DOWNLOAD_BYTES
from maxd.browser.driver.types import BrowserConfig
from maxd.providers.base import Done
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore, migrations
from maxd.store.conversation_delete import delete_conversation
from maxd.store.db import connect, connect_existing, initialize_database
from maxd.store.run_artifacts import ArtifactStore, OpenArtifact
from support.waits import HANG_GUARD_SECONDS


@pytest.fixture
def artifacts(tmp_path: Path) -> tuple[Settings, httpx.Client, str, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    conversation = ConversationStore(settings.database_path).create_conversation(None)
    run = RunStore(settings.database_path).create_run(conversation.id)
    token = DeviceTokenStore(settings.database_path).create_device_token("phone")
    headers = {"Authorization": f"Bearer {token}", "X-Max-API": str(API_VERSION)}
    return settings, cast(httpx.Client, TestClient(app)), run.id, headers


def _write(settings: Settings, run_id: str, folder: str, name: str) -> Path:
    path = settings.runs_dir / run_id / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"synthetic run file")
    return path


@pytest.mark.parametrize("kind", ["downloads", "outputs"])
def test_device_downloads_a_published_run_file(
    artifacts: tuple[Settings, httpx.Client, str, dict[str, str]], kind: str
) -> None:
    """The owner-expectation audit found no path from completed run files to the phone."""
    settings, client, run_id, headers = artifacts
    name = "résumé résumé.txt"
    path = _write(settings, run_id, kind, name)
    store = ArtifactStore(settings)
    identifier = (
        store.publish_download(run_id, name)
        if kind == "downloads"
        else store.publish_output(run_id, name)
    )
    assert identifier is not None
    url = f"/v1/runs/{run_id}/artifacts/{identifier}"
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"Authorization": headers["Authorization"]}).status_code == 426
    assert (
        client.get(f"/v1/runs/not-this-run/artifacts/{identifier}", headers=headers).status_code
        == 404
    )
    assert (
        client.get(f"/v1/runs/{run_id}/artifacts/{quote(name)}", headers=headers).status_code == 404
    )
    answer = client.get(url, headers=headers)
    assert answer.status_code == 200 and answer.content == path.read_bytes()
    assert answer.headers["Content-Type"] == "application/octet-stream"
    assert answer.headers["Content-Disposition"] == f"attachment; filename*=UTF-8''{quote(name)}"
    assert answer.headers["X-Content-Type-Options"] == "nosniff"
    assert answer.headers["Cache-Control"] == "no-store"
    assert int(answer.headers["Content-Length"]) == path.stat().st_size


@pytest.mark.parametrize("form", ["directory", "symlink", "hardlink", "large", "absent"])
def test_publication_requires_a_bounded_private_regular_file(
    artifacts: tuple[Settings, httpx.Client, str, dict[str, str]], form: str
) -> None:
    """The task's file confinement and size limits apply before the ID is issued."""
    settings, _client, run_id, _headers = artifacts
    name = "fixture.txt"
    path = settings.runs_dir / run_id / "downloads" / name
    path.parent.mkdir(parents=True)
    if form == "directory":
        path.mkdir()
    elif form in {"symlink", "hardlink"}:
        ordinary = _write(settings, run_id, "outputs", "ordinary.txt")
        if form == "symlink":
            path.symlink_to(ordinary)
        else:
            os.link(ordinary, path)
    elif form == "large":
        with path.open("wb") as file:
            file.truncate(MAX_DOWNLOAD_BYTES + 1)
    assert ArtifactStore(settings).publish_download(run_id, name) is None


def test_a_published_file_must_still_match_when_served(
    artifacts: tuple[Settings, httpx.Client, str, dict[str, str]],
) -> None:
    """The task's attachment reference names a specific completed file, not its replacement."""
    settings, client, run_id, headers = artifacts
    path = _write(settings, run_id, "downloads", "fixture.txt")
    identifier = ArtifactStore(settings).publish_download(run_id, path.name)
    assert identifier is not None
    path.rename(path.with_suffix(".old"))
    path.write_bytes(b"replacement fixture")
    assert (
        client.get(f"/v1/runs/{run_id}/artifacts/{identifier}", headers=headers).status_code == 404
    )


def test_a_metadata_only_change_keeps_a_published_file_served(
    artifacts: tuple[Settings, httpx.Client, str, dict[str, str]],
) -> None:
    """Found by review-508: ctime in the stored identity turned a harmless chmod into a 404."""
    settings, client, run_id, headers = artifacts
    path = _write(settings, run_id, "outputs", "fixture.txt")
    identifier = ArtifactStore(settings).publish_output(run_id, path.name)
    assert identifier is not None
    before = path.stat()
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    # The coarse ctime clock may not have ticked since the write; chmod until it does.
    while path.stat().st_ctime_ns == before.st_ctime_ns:
        assert time.monotonic() < deadline
        path.chmod(0o640 if path.stat().st_mode & 0o004 else 0o644)
    assert path.stat().st_mtime_ns == before.st_mtime_ns
    answer = client.get(f"/v1/runs/{run_id}/artifacts/{identifier}", headers=headers)
    assert answer.status_code == 200 and answer.content == path.read_bytes()


def test_only_active_owner_devices_can_fetch_and_deleted_run_ids_expire(
    artifacts: tuple[Settings, httpx.Client, str, dict[str, str]],
) -> None:
    """The audit fix must cover device pairing and run lifecycle, not just file lookup."""
    settings, client, run_id, headers = artifacts
    path = _write(settings, run_id, "outputs", "notes.txt")
    identifier = ArtifactStore(settings).publish_output(run_id, path.name)
    assert identifier is not None
    url = f"/v1/runs/{run_id}/artifacts/{identifier}"
    devices = DeviceTokenStore(settings.database_path)
    local = devices.replace_local_token("Mac test")
    owner_headers = {**headers, "Authorization": f"Bearer {local}"}
    assert client.get(url, headers=owner_headers).status_code == 200
    now = datetime.now(UTC)
    _, pending = devices.create_pending("Waiting", None, now, 60, None)
    assert (
        client.get(url, headers={**headers, "Authorization": f"Bearer {pending}"}).status_code
        == 403
    )
    paired = devices.lookup(headers["Authorization"].removeprefix("Bearer "))
    owner = devices.lookup(local)
    assert owner is not None and paired is not None
    assert devices.revoke(owner, paired.id, now) == "revoked"
    assert client.get(url, headers=headers).status_code == 401
    runs = RunStore(settings.database_path)
    run = runs.get_run(run_id)
    assert run is not None
    assert runs.finish_existing_run(run, Done(), "")
    assert (
        delete_conversation(
            settings.database_path, settings.attachments_dir, run.require_conversation_id()
        )
        == "deleted"
    )
    assert path.is_file()
    assert client.get(url, headers=owner_headers).status_code == 404


@pytest.mark.parametrize("level", [1, 2, 3])
def test_artifact_root_and_subdirectories_must_be_real(
    artifacts: tuple[Settings, httpx.Client, str, dict[str, str]],
    level: int,
) -> None:
    """The review required no link following at any component of the run's file location."""
    settings, client, run_id, headers = artifacts
    path = _write(settings, run_id, "downloads", "fixture.txt")
    store = ArtifactStore(settings)
    identifier = store.publish_download(run_id, path.name)
    assert identifier is not None
    folder = path.parents[level - 1]
    moved = folder.rename(folder.with_name(folder.name + "-moved"))
    folder.symlink_to(moved, target_is_directory=True)
    url = f"/v1/runs/{run_id}/artifacts/{identifier}"
    assert client.get(url, headers=headers).status_code == 404


class _DownloadFixture:
    url = "https://example.test/fixture.txt"
    suggested_filename = "fixture.txt"

    def __init__(self, source: Path) -> None:
        self.source = source

    async def path(self) -> Path:
        return self.source

    async def failure(self) -> None:
        return None

    async def save_as(self, path: Path) -> None:
        path.write_bytes(self.source.read_bytes())

    async def delete(self) -> None:
        pass


def test_browser_publishes_only_after_save_completes(
    artifacts: tuple[Settings, httpx.Client, str, dict[str, str]],
) -> None:
    """The owner-expectation audit found that browser downloads never became attachments."""
    settings, client, run_id, headers = artifacts
    notes: list[str] = []
    config = replace(BrowserConfig.from_settings(settings), max_download_bytes=8)
    files = RunFiles(config, lambda _, note: notes.append(note))
    source = settings.data_dir / "browser-fixture"
    download = cast(Download, _DownloadFixture(source))

    # _save keys cancellation by page identity; this fixture never drives it.
    page = cast(Page, object())

    async def save() -> None:
        source.write_bytes(b"fixture")
        await files._save(run_id, page, download, "fixture.txt", None)  # pyright: ignore[reportPrivateUsage]
        source.write_bytes(b"over the limit")
        await files._save(run_id, page, download, "too-large.txt", None)  # pyright: ignore[reportPrivateUsage]

    asyncio.run(save())
    with closing(connect_existing(settings.database_path)) as db:
        records = db.execute("SELECT id, name FROM run_artifacts WHERE run_id = ?", (run_id,))
        found = [(str(identifier), str(name)) for identifier, name in records.fetchall()]
    assert len(found) == 1
    identifier, name = found[0]
    assert name == "fixture.txt"
    assert len(notes) == 2 and "larger than" in notes[1]
    result = client.get(f"/v1/runs/{run_id}/artifacts/{identifier}", headers=headers)
    assert result.status_code == 200 and result.content == b"fixture"


def test_cancelling_a_transfer_closes_a_late_pool_open(
    artifacts: tuple[Settings, httpx.Client, str, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 452 review: direct task cancellation must not abandon an open descriptor."""
    settings, _client, run_id, _headers = artifacts
    path = _write(settings, run_id, "downloads", "fixture.txt")
    store = ArtifactStore(settings)
    identifier = store.publish_download(run_id, path.name)
    assert identifier is not None
    opened, release, finished = Event(), Event(), Event()
    descriptor: list[int] = []
    real_open = ArtifactStore.open
    transfer = _Transfer()

    def hold_open(self: ArtifactStore, target_run: str, target_id: str) -> OpenArtifact | None:
        artifact = real_open(self, target_run, target_id)
        assert artifact is not None
        descriptor.append(artifact.fd)
        opened.set()
        if not release.wait(HANG_GUARD_SECONDS):
            os.close(artifact.fd)
            raise AssertionError("late worker was not released")
        return artifact

    def pool_open() -> OpenArtifact | None:
        try:
            return transfer.open(store, run_id, identifier)
        finally:
            finished.set()

    async def response() -> None:
        try:
            await run_in_threadpool(pool_open)
        finally:
            transfer.close()

    async def scenario() -> None:
        task = asyncio.create_task(response())
        try:
            assert await asyncio.to_thread(opened.wait, HANG_GUARD_SECONDS)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            release.set()
        assert await asyncio.to_thread(finished.wait, HANG_GUARD_SECONDS)

    monkeypatch.setattr(ArtifactStore, "open", hold_open)
    asyncio.run(scenario())
    with pytest.raises(OSError) as exc:
        os.fstat(descriptor[0])
    assert exc.value.errno == errno.EBADF


def test_artifact_migration_keeps_preexisting_runs_publishable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 452: upgrade a prior store without changing its run or chat IDs."""
    settings = Settings(data_dir=tmp_path)
    current = migrations.MIGRATIONS
    artifact_migration = next(
        i for i, sql in enumerate(current) if "CREATE TABLE run_artifacts (" in sql
    )
    with monkeypatch.context() as prior:
        prior.setattr(migrations, "MIGRATIONS", current[:artifact_migration])
        chat = ConversationStore(settings.database_path).create_conversation("Existing chat")
        # The prior schema has no runs.kind (task 544), so the row is written
        # the way that build wrote it, not through the current RunStore.
        run_id = "0123456789abcdef0123456789abcdef"
        with closing(connect(settings.database_path)) as db, db:
            db.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at)"
                " VALUES (?, ?, 'running', '2026-01-01T00:00:00+00:00')",
                (run_id, chat.id),
            )
    initialize_database(settings.database_path)
    with closing(connect_existing(settings.database_path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == migrations.known_count()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    run = RunStore(settings.database_path).get_run(run_id)
    assert run is not None
    assert run.conversation_id == chat.id
    assert run.kind == "chat"
    file = _write(settings, run_id, "downloads", "report.txt")
    assert ArtifactStore(settings).publish_download(run_id, file.name) is not None
