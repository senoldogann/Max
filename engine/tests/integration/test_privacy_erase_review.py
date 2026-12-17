"""The owner erase against what review-386 found on PR #386 (task 457).

Each test turns one of the review's probes (/w/review-386-probes) into a
regression test through the real route. Every test builds
``Settings(data_dir=tmp_path)``; nothing here can touch the owner's install.
"""

import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI
from fastapi.testclient import TestClient

import maxd.privacy.erase as erase_module
from maxd.agent.tools.shell import ShellTools
from maxd.api.app import _create_app  # pyright: ignore[reportPrivateUsage]
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.browser.teach_service import TeachService
from maxd.memory.files import MemoryFiles
from maxd.pairing.state import Pairing
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.db import connect
from maxd.store.device_proof import encode_base64url
from maxd.store.local_token import ensure_local_token
from support.hook_fixture import FakeHookSecrets
from support.waits import HANG_GUARD_SECONDS

_API = {"X-Max-API": "3"}
_ERASE = {"confirm": "erase"}


class _FakeShell:
    """Records which chats' background jobs were killed."""

    def __init__(self) -> None:
        self.killed: list[str] = []
        self.killed_all = 0

    async def kill_chat_jobs(self, conversation_id: str) -> None:
        self.killed.append(conversation_id)

    async def kill_all_jobs(self) -> None:
        self.killed_all += 1


def _app(
    tmp_path: Path, shell: _FakeShell | None = None, hooks: FakeHookSecrets | None = None
) -> tuple[FastAPI, Settings, dict[str, str]]:
    settings = Settings(data_dir=tmp_path, log_dir=tmp_path.parent / f"{tmp_path.name}-logs")
    browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
    app = _create_app(
        settings,
        None,
        browser,
        None,
        None,
        None,
        shell_tools=cast(ShellTools | None, shell),
        hook_secrets=hooks or FakeHookSecrets(),
    )
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    token = file.read_text(encoding="utf-8").strip()
    return app, settings, {**_API, "Authorization": f"Bearer {token}"}


def _client(app: FastAPI) -> httpx.Client:
    return cast(httpx.Client, TestClient(app, raise_server_exceptions=False))


def _pair(client: httpx.Client, local: dict[str, str]) -> tuple[int, dict[str, str]]:
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    code = client.post("/v1/pairing", headers=local).json()["code"]
    exchanged = client.post(
        "/v1/pairing/exchange",
        json={
            "code": code,
            "device_name": "Ayşe's phone",
            "proof_public_key": encode_base64url(der),
        },
    )
    device_id = cast(int, exchanged.json()["device_id"])
    decided = client.post(
        f"/v1/pairing/pending/{device_id}/decision", json={"allow": True}, headers=local
    )
    assert decided.status_code == 204, decided.text
    return device_id, {**_API, "Authorization": f"Bearer {exchanged.json()['token']}"}


def _chat(settings: Settings, text: str) -> str:
    store = ConversationStore(settings.database_path)
    chat = store.create_conversation("Plan")
    _ = store.add_message(chat.id, "user", text)
    return chat.id


def _one(settings: Settings, query: str, *args: object) -> object:
    with closing(connect(settings.database_path)) as db:
        return cast(tuple[object, ...], db.execute(query, args).fetchone())[0]


def test_a_failure_after_the_commit_still_closes_the_revoked_phone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-386 finding 1 (reviewer P2): a reseed that failed after the commit
    answered 500 before the phone's live socket was told to close."""
    notified: list[int] = []
    original_notify = Pairing.notify

    def spy(self: Pairing) -> None:
        notified.append(1)
        original_notify(self)

    monkeypatch.setattr(Pairing, "notify", spy)
    app, settings, local = _app(tmp_path)
    _ = _chat(settings, "secret plans")
    with _client(app) as client:
        device_id, _phone = _pair(client, local)
        with app.state.device_sessions.watch(device_id) as closed:
            notified.clear()

            def disk_full(self: MemoryFiles) -> None:
                raise OSError(28, "No space left on device")

            monkeypatch.setattr(MemoryFiles, "ensure_seeded", disk_full)
            erased = client.post("/v1/privacy/erase", headers=local, json=_ERASE)
            assert erased.status_code == 200, erased.text
            assert set(erased.json()["failed_paths"]) >= {"SOUL.md", "MEMORY.md"}
            assert closed.is_set()
            assert notified


def test_the_erase_leaves_the_event_loop_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-386 finding 2: the erase ran SQLite and file work on the event
    loop, so /v1/health waited for it (98.7 s with a reader open)."""
    app, settings, local = _app(tmp_path)
    _ = _chat(settings, "hello")
    inside, release = threading.Event(), threading.Event()
    original = erase_module.erase_files

    def held(data_dir: Path) -> tuple[int, tuple[str, ...]]:
        inside.set()
        assert release.wait(HANG_GUARD_SECONDS)
        return original(data_dir)

    monkeypatch.setattr(erase_module, "erase_files", held)
    answered: list[int] = []
    with _client(app) as client:
        eraser = threading.Thread(
            target=lambda: answered.append(
                client.post("/v1/privacy/erase", headers=local, json=_ERASE).status_code
            )
        )
        eraser.start()
        try:
            assert inside.wait(HANG_GUARD_SECONDS)
            health: list[int] = []
            prober = threading.Thread(
                target=lambda: health.append(client.get("/v1/health").status_code)
            )
            prober.start()
            prober.join(HANG_GUARD_SECONDS)
            assert health == [200]
        finally:
            release.set()
            eraser.join(HANG_GUARD_SECONDS)
    assert answered == [200]


def test_a_store_a_reader_holds_is_named_not_reported_clean(tmp_path: Path) -> None:
    """review-386 findings 2 and 10: with a read snapshot open the WAL could not
    be truncated, the erase waited out 20 busy timeouts and still answered
    ``failed_paths: []`` while the WAL held the erased text."""
    app, settings, local = _app(tmp_path)
    _ = _chat(settings, "zqxwalmarker " * 40)
    with _client(app) as client, closing(sqlite3.connect(settings.database_path)) as reader:
        reader.execute("BEGIN")
        _ = reader.execute("SELECT COUNT(*) FROM messages").fetchone()
        erased = client.post("/v1/privacy/erase", headers=local, json=_ERASE)
        reader.rollback()
    assert erased.status_code == 200, erased.text
    assert settings.database_path.name in erased.json()["failed_paths"]


def test_the_erase_removes_the_mac_app_files_in_the_data_dir(tmp_path: Path) -> None:
    """review-386 finding 3 (attacker a2): the Mac app keeps unsent messages,
    unsent reports and crashed store copies in the same folder. Unsent
    notification replies were left behind, found by dot's audit of main
    d7a237a5 (task 733)."""
    app, _settings, local = _app(tmp_path)
    left = {
        "PendingChat/scope-1/0F1E2D3C.json": '{"text": "owner"}',
        "ReportOutbox/1b2c3d4e.json": '{"description": "owner"}',
        "ReportOutbox/1b2c3d4e.jpg": "owner",
        "ReportOutbox/app-metrics.json": "[]",
        "NotificationReplies/scope-1/5A6B7C8D.json": '{"text": "owner"}',
        ".diagnostic-downloads/00000000000000000000000000000001.zip": "owner",
        ".max-db-backup-0A1B2C3D/maxd-1.0.sqlite3": "owner",
        ".max-db-restore-0A1B2C3D/maxd.sqlite3": "owner",
    }
    for name, text in left.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    with _client(app) as client:
        erased = client.post("/v1/privacy/erase", headers=local, json=_ERASE)
    assert erased.status_code == 200, erased.text
    for name in (
        "PendingChat",
        "ReportOutbox",
        "NotificationReplies",
        ".diagnostic-downloads",
        ".max-db-backup-0A1B2C3D",
        ".max-db-restore-0A1B2C3D",
    ):
        assert not (tmp_path / name).exists(), name


def test_the_erase_closes_chrome_and_the_lesson_before_the_profile_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-386 finding 4 (attacker a4_chrome): the profile was deleted under
    a running Chrome, which stayed signed in as the owner."""
    profile_at_close: list[bool] = []
    lessons: list[str] = []

    async def reset(self: BrowserService) -> bool:
        profile_at_close.append((tmp_path / "chrome-profile" / "Default").is_dir())
        return True

    async def end_lesson(self: TeachService) -> None:
        lessons.append("ended")

    monkeypatch.setattr(BrowserService, "reset", reset, raising=False)
    monkeypatch.setattr(TeachService, "end_lesson", end_lesson, raising=False)
    app, _settings, local = _app(tmp_path)
    (tmp_path / "chrome-profile" / "Default").mkdir(parents=True)
    with _client(app) as client:
        erased = client.post("/v1/privacy/erase", headers=local, json=_ERASE)
    assert erased.status_code == 200, erased.text
    assert profile_at_close == [True]
    assert lessons == ["ended"]
    assert erased.json()["failed_paths"] == []
    assert not (tmp_path / "chrome-profile").exists()


def test_a_refused_proof_stops_no_run(tmp_path: Path) -> None:
    """review-386 finding 6 (reviewer P1): a bad proof answered 403 after every
    run had already been stopped."""
    app, settings, local = _app(tmp_path)
    chat_id = _chat(settings, "hello")
    with closing(connect(settings.database_path)) as db, db:
        db.execute(
            "INSERT INTO runs(id, conversation_id, status, created_at)"
            " VALUES ('r1', ?, 'running', ?)",
            (chat_id, datetime.now(UTC).isoformat()),
        )
    with _client(app) as client:
        _, phone = _pair(client, local)
        refused = client.post(
            "/v1/privacy/erase",
            headers=phone,
            json={**_ERASE, "proof": {"challenge_id": "bogus", "signature": "AAAA"}},
        )
    assert refused.status_code == 403, refused.text
    assert _one(settings, "SELECT status FROM runs WHERE id = 'r1'") == "running"


def test_the_erase_deletes_the_schedules_hook_secrets(tmp_path: Path) -> None:
    """review-386 finding 7 (reviewer P4): the Keychain kept a hook secret of a
    schedule the erase had deleted."""
    hooks = FakeHookSecrets()
    app, _settings, local = _app(tmp_path, hooks=hooks)
    with _client(app) as client:
        created = client.post(
            "/v1/schedules",
            headers=local,
            json={
                "prompt": "Check the build",
                "kind": "cron",
                "cron": "0 9 * * *",
                "timezone": "UTC",
                "needs_desktop": False,
                "approval_mode": "ask_risky",
                "provider": "claude-subscription",
                "enabled": True,
            },
        )
        assert created.status_code in (200, 201), created.text
        armed = client.post(f"/v1/schedules/{created.json()['id']}/hook-secret", headers=local)
        assert armed.status_code in (200, 201), armed.text
        assert hooks.values
        erased = client.post("/v1/privacy/erase", headers=local, json=_ERASE)
    assert erased.status_code == 200, erased.text
    assert hooks.values == {}


def test_the_erase_kills_the_erased_chats_shell_jobs(tmp_path: Path) -> None:
    """review-386 finding 8 (reviewer P3): deleting a chat killed its jobs, the
    erase did not."""
    shell = _FakeShell()
    app, settings, local = _app(tmp_path, shell=shell)
    chats = {_chat(settings, "one"), _chat(settings, "two")}
    with _client(app) as client:
        erased = client.post("/v1/privacy/erase", headers=local, json=_ERASE)
    assert erased.status_code == 200, erased.text
    assert set(shell.killed) == chats


def test_the_erase_clears_paired_names_and_counts_only_active_devices(tmp_path: Path) -> None:
    """review-386 finding 9 (attacker a1) and reviewer P10: revoked rows kept the
    device names and tailnet login, and a device revoked long ago was counted
    as unpaired again."""
    app, settings, local = _app(tmp_path)
    with _client(app) as client:
        old_id, _ = _pair(client, local)
        assert client.delete(f"/v1/devices/{old_id}", headers=local).status_code in (200, 204)
        _pair(client, local)
        with closing(connect(settings.database_path)) as db, db:
            db.execute(
                "UPDATE devices SET tailscale_login = 'ayse@example.com' WHERE kind = 'paired'"
            )
        erased = client.post("/v1/privacy/erase", headers=local, json=_ERASE)
    assert erased.status_code == 200, erased.text
    assert erased.json()["unpaired_devices"] == 1
    query = (
        "SELECT COUNT(*) FROM devices WHERE kind = 'paired'"
        " AND (name != '' OR tailscale_login IS NOT NULL OR revoked_at IS NULL)"
    )
    assert _one(settings, query) == 0
