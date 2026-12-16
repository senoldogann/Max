"""Export, erase and the privacy counts, against one throwaway data dir.

Every test builds ``Settings(data_dir=tmp_path)``; the erase never sees
another directory, so nothing here can touch the owner's install.
"""

import io
import json
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.memory import DEFAULT_TEMPLATES_DIR
from maxd.privacy.erase import EraseStoreMissing, erase_max
from maxd.schedules.models import GoalSpec, ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.db import connect
from maxd.store.device_proof import canonical_proof_bytes, encode_base64url
from maxd.store.goals import GoalStore, ScheduleStore
from maxd.store.local_token import ensure_local_token

_API = {"X-Max-API": "3"}


def _app(tmp_path: Path) -> tuple[httpx.Client, Settings, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    token = file.read_text(encoding="utf-8").strip()
    return (
        cast(httpx.Client, TestClient(app)),
        settings,
        {**_API, "Authorization": f"Bearer {token}"},
    )


def _one_chat(settings: Settings) -> None:
    store = ConversationStore(settings.database_path)
    chat = store.create_conversation("Çay molası")
    _ = store.add_message(chat.id, "user", "Bugün ne var?")


def _goal_and_schedule(settings: Settings) -> None:
    goal = GoalStore(settings.database_path).create(GoalSpec(title="Kitap oku", category="kişisel"))
    _ = ScheduleStore(settings.database_path).create(_schedule_spec(goal.id), datetime.now(UTC))


def _schedule_spec(goal_id: str) -> ScheduleSpec:
    return ScheduleSpec(
        goal_id=goal_id,
        prompt="Bana bir kitap öner",
        kind="cron",
        cron="0 9 * * *",
        timezone="Europe/Istanbul",
        needs_desktop=False,
        approval_mode="ask_risky",
        provider="claude-subscription",
        enabled=True,
    )


def test_privacy_summary_counts_what_max_keeps(tmp_path: Path) -> None:
    client, settings, headers = _app(tmp_path)
    _one_chat(settings)
    _goal_and_schedule(settings)
    with client:
        summary = client.get("/v1/privacy", headers=headers)
        assert summary.status_code == 200, summary.text
        assert summary.headers["cache-control"] == "no-store"
        assert summary.json() == {
            # The owner's chat, and the home chat the schedule keeps its runs in
            # (tasks 565-567 on main): both hold the owner's data and both are erased.
            "conversations": 2,
            "messages": 1,
            "goals": 1,
            "schedules": 1,
            "paired_devices": 0,
            "memory_bytes": sum(
                (tmp_path / name).stat().st_size for name in ("IDENTITY.md", "SOUL.md", "MEMORY.md")
            ),
        }


def test_export_is_one_zip_of_chats_memory_schedules_and_settings(tmp_path: Path) -> None:
    client, settings, headers = _app(tmp_path)
    _one_chat(settings)
    _goal_and_schedule(settings)
    (tmp_path / "MEMORY.md").write_text("Owner memory\n", encoding="utf-8")
    with client:
        response = client.get("/v1/privacy/export", headers=headers)
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/zip"
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["content-disposition"].startswith(
            'attachment; filename="max-export-'
        )
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
    chats = cast(list[dict[str, object]], json.loads(entries["chats.json"]))
    assert chats[0]["title"] == "Çay molası"
    messages = cast(list[dict[str, object]], chats[0]["messages"])
    assert messages[0]["text"] == "Bugün ne var?"
    assert entries["memory/MEMORY.md"].decode("utf-8") == "Owner memory\n"
    assert entries["memory/SOUL.md"].decode("utf-8") == (
        DEFAULT_TEMPLATES_DIR / "SOUL.md"
    ).read_text(encoding="utf-8")
    schedules = cast(dict[str, list[dict[str, object]]], json.loads(entries["schedules.json"]))
    assert [goal["title"] for goal in schedules["goals"]] == ["Kitap oku"]
    assert [schedule["prompt"] for schedule in schedules["schedules"]] == ["Bana bir kitap öner"]
    settings_document = cast(dict[str, object], json.loads(entries["settings.json"]))
    assert settings_document["provider"] == "claude-subscription"


def test_erase_needs_the_typed_word_and_changes_nothing_without_it(tmp_path: Path) -> None:
    client, settings, headers = _app(tmp_path)
    _one_chat(settings)
    with client:
        for body in ({}, {"confirm": ""}, {"confirm": "sil"}, {"confirm": "erase max"}):
            refused = client.post("/v1/privacy/erase", headers=headers, json=body)
            assert refused.status_code in (403, 422), refused.text
        assert client.get("/v1/privacy", headers=headers).json()["messages"] == 1
        assert client.get("/v1/conversations", headers=headers).json() != []


def test_local_erase_wipes_the_data_dir_and_keeps_this_mac_connected(tmp_path: Path) -> None:
    client, settings, headers = _app(tmp_path)
    _one_chat(settings)
    _goal_and_schedule(settings)
    (tmp_path / "MEMORY.md").write_text("Private memory\n", encoding="utf-8")
    (tmp_path / "ideas.json").write_text('{"ideas": []}', encoding="utf-8")
    for name in ("memory-backups", "reports", "health", "backups"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "kept.txt").write_text("old\n", encoding="utf-8")
    with client:
        erased = client.post("/v1/privacy/erase", headers=headers, json={"confirm": "ERASE"})
        assert erased.status_code == 200, erased.text
        body = erased.json()
        assert body["erased"] is True
        assert body["unpaired_devices"] == 0
        assert body["failed_paths"] == []
        assert body["removed_rows"] >= 3
        # Only paths that existed count (review-386 P8: every planned path was
        # counted): ideas.json, memory-backups, reports, health, backups, IDENTITY.md,
        # SOUL.md, MEMORY.md, and browser-tabs.json (written on Chrome close).
        assert body["removed_paths"] == 9
        # The Mac's own token still works: the erase keeps the local credential.
        counts = client.get("/v1/privacy", headers=headers).json()
        assert counts["conversations"] == 0
        assert counts["messages"] == 0
        assert counts["goals"] == 0
        assert counts["schedules"] == 0
    assert (tmp_path / "MEMORY.md").read_text(encoding="utf-8") == (
        DEFAULT_TEMPLATES_DIR / "MEMORY.md"
    ).read_text(encoding="utf-8")
    assert (tmp_path / "SOUL.md").read_text(encoding="utf-8") == (
        DEFAULT_TEMPLATES_DIR / "SOUL.md"
    ).read_text(encoding="utf-8")
    for name in ("ideas.json", "memory-backups", "reports", "health", "backups"):
        assert not (tmp_path / name).exists(), name


def _pair(client: httpx.Client, local: dict[str, str]) -> tuple[int, dict[str, str], object]:
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    issue = client.post("/v1/pairing", headers=local)
    assert issue.status_code == 200, issue.text
    exchanged = client.post(
        "/v1/pairing/exchange",
        json={
            "code": issue.json()["code"],
            "device_name": "phone",
            "proof_public_key": encode_base64url(der),
        },
    )
    assert exchanged.status_code == 200, exchanged.text
    device_id = cast(int, exchanged.json()["device_id"])
    decision = client.post(
        f"/v1/pairing/pending/{device_id}/decision", json={"allow": True}, headers=local
    )
    assert decision.status_code == 204
    token = cast(str, exchanged.json()["token"])
    return device_id, {**_API, "Authorization": f"Bearer {token}"}, private


def _signed_erase(
    client: httpx.Client, headers: dict[str, str], device_id: int, private: object
) -> dict[str, str]:
    created = client.post("/v1/policy/challenges", headers=headers)
    assert created.status_code == 201, created.text
    nonce = cast(str, created.json()["nonce"])
    canonical = canonical_proof_bytes(device_id, "erase", "none", "none", "none", "erase", nonce)
    key = cast(ec.EllipticCurvePrivateKey, private)
    signature = encode_base64url(key.sign(canonical, ec.ECDSA(hashes.SHA256())))
    return {"challenge_id": cast(str, created.json()["challenge_id"]), "signature": signature}


def test_erase_refuses_a_data_dir_with_no_store_and_writes_nothing(tmp_path: Path) -> None:
    empty = tmp_path / "not-a-data-dir"
    empty.mkdir()
    settings = Settings(data_dir=empty)
    with pytest.raises(EraseStoreMissing):
        erase_max(settings)
    assert list(empty.iterdir()) == []


def test_a_paired_device_needs_face_id_proof_and_gets_unpaired(tmp_path: Path) -> None:
    client, settings, local = _app(tmp_path)
    _one_chat(settings)
    with client:
        device_id, phone, private = _pair(client, local)
        refused = client.post("/v1/privacy/erase", headers=phone, json={"confirm": "erase"})
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"]["code"] == "needs_device_proof"
        assert client.get("/v1/privacy", headers=local).json()["messages"] == 1

        proof = _signed_erase(client, phone, device_id, private)
        erased = client.post(
            "/v1/privacy/erase", headers=phone, json={"confirm": "erase", "proof": proof}
        )
        assert erased.status_code == 200, erased.text
        assert erased.json()["unpaired_devices"] == 1
        # The phone is unpaired; the Mac keeps its own token and its data is gone.
        assert client.get("/v1/privacy", headers=phone).status_code == 401
        assert client.get("/v1/privacy", headers=local).json()["messages"] == 0


def _rows(settings: Settings, table: str) -> int:
    with closing(connect(settings.database_path)) as db:
        row = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    return cast(int, row[0])


def _erased(client: httpx.Client, headers: dict[str, str]) -> dict[str, object]:
    response = client.post("/v1/privacy/erase", headers=headers, json={"confirm": "erase"})
    assert response.status_code == 200, response.text
    return cast(dict[str, object], response.json())


def test_erase_removes_an_attachment_before_its_message_and_chat(tmp_path: Path) -> None:
    """An attachment holds its chat and message by FK; the erase must not 500."""
    client, settings, headers = _app(tmp_path)
    store = ConversationStore(settings.database_path)
    chat = store.create_conversation("Fiş")
    message = store.add_message(chat.id, "user", "Fişi kaydettim")
    with closing(connect(settings.database_path)) as db, db:
        db.execute(
            "INSERT INTO attachments("
            " id, conversation_id, message_id, kind, name, media_type, byte_size, sha256,"
            " created_at"
            ") VALUES (?, ?, ?, 'text', 'receipt.txt', 'text/plain', 12, ?, ?)",
            ("a1", chat.id, message.id, "a" * 64, datetime.now(UTC).isoformat()),
        )
    with client:
        _erased(client, headers)
        assert client.get("/v1/privacy", headers=headers).json()["conversations"] == 0
    assert _rows(settings, "attachments") == 0


def test_erase_removes_a_secret_request_card_before_its_run(tmp_path: Path) -> None:
    """A pending secret request holds its run by FK; the erase must not 500."""
    client, settings, headers = _app(tmp_path)
    chat_id = ConversationStore(settings.database_path).create_conversation("Giriş").id
    now = datetime.now(UTC).isoformat()
    with closing(connect(settings.database_path)) as db, db:
        db.execute(
            "INSERT INTO runs(id, conversation_id, status, created_at) VALUES (?, ?, 'done', ?)",
            ("r1", chat_id, now),
        )
        db.execute(
            "INSERT INTO secret_requests("
            " id, run_id, label, reason, site, kind, status, created_at"
            ") VALUES ('s1', 'r1', 'Şifre', 'giriş için', 'example.com', 'password', 'pending', ?)",
            (now,),
        )
    with client:
        _erased(client, headers)
    assert _rows(settings, "secret_requests") == 0
    assert _rows(settings, "runs") == 0


def test_erase_removes_a_sub_goal_before_its_parent(tmp_path: Path) -> None:
    """goals.parent_id is ON DELETE RESTRICT; a sub-goal must go first."""
    client, settings, headers = _app(tmp_path)
    goals = GoalStore(settings.database_path)
    parent = goals.create(GoalSpec(title="Kitap", category="kişisel"))
    _ = goals.create(GoalSpec(title="Bölüm 1", category="kişisel", parent_id=parent.id))
    with client:
        _erased(client, headers)
    assert _rows(settings, "goals") == 0


@pytest.mark.parametrize("depth", [3, 4])
def test_erase_removes_a_goal_tree_of_any_depth(tmp_path: Path, depth: int) -> None:
    """Found by dot's audit of main d7a237a5 (task 733): with a grandchild
    goal the erase deleted every sub-goal in one statement, hit the RESTRICT
    reference from the grandchild and failed with all goals left."""
    client, settings, headers = _app(tmp_path)
    goals = GoalStore(settings.database_path)
    parent_id = goals.create(GoalSpec(title="Kitap", category="kişisel")).id
    for level in range(1, depth):
        spec = GoalSpec(title=f"Seviye {level}", category="kişisel", parent_id=parent_id)
        parent_id = goals.create(spec).id
    assert _rows(settings, "goals") == depth
    with client:
        _erased(client, headers)
    assert _rows(settings, "goals") == 0


def test_erase_removes_what_runs_and_the_installer_left_on_disk(tmp_path: Path) -> None:
    """Attachments, run files, the workspace, browser state and an old store go too."""
    settings = _app(tmp_path)[1]
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep\n", encoding="utf-8")
    for name in ("runs", "workspace"):
        (tmp_path / name).mkdir(exist_ok=True)
        (tmp_path / name / "left.txt").write_text("old\n", encoding="utf-8")
    recordings = tmp_path / "browser-actions" / "schedules"
    recordings.mkdir(parents=True)
    (recordings / "one.json").write_text("{}", encoding="utf-8")
    (tmp_path / "browser-tabs.json").write_text("{}", encoding="utf-8")
    attachments = tmp_path / "attachments"
    attachments.mkdir(exist_ok=True)
    (attachments / "receipt.txt").write_text("old\n", encoding="utf-8")
    replaced = tmp_path / "database-replaced-20261214T090000Z"
    # A symlink is unlinked, never followed: the directory it names stays whole.
    replaced.symlink_to(outside, target_is_directory=True)
    # Straight at the erase: a stopped engine writes its own empty ledger back.
    result = erase_max(settings)
    assert result.failed_paths == ()
    for name in (
        "attachments",
        "runs",
        "workspace",
        "browser-actions",
        "browser-tabs.json",
        replaced.name,
    ):
        leftover = tmp_path / name
        assert not leftover.exists() and not leftover.is_symlink(), name
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep\n"


def test_erase_reseeds_the_owner_identity_and_export_carries_it(tmp_path: Path) -> None:
    """Found in review-423 after merging main: the privacy erase and export
    (review-386) knew only SOUL.md and MEMORY.md, so an erase left the
    owner's IDENTITY.md (and a crashed write's temp copy) in place and the
    export left it out."""
    client, _settings, headers = _app(tmp_path)
    owned = "# IDENTITY.md\n\n- **Name:** zqxIdentityMarkzq\n"
    (tmp_path / "IDENTITY.md").write_text(owned, encoding="utf-8")
    (tmp_path / ".IDENTITY.md.a1b2.tmp").write_text(owned, encoding="utf-8")
    with client:
        response = client.get("/v1/privacy/export", headers=headers)
        assert response.status_code == 200, response.text
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.read("memory/IDENTITY.md").decode("utf-8") == owned
        erased = client.post("/v1/privacy/erase", headers=headers, json={"confirm": "ERASE"})
        assert erased.status_code == 200, erased.text
        assert erased.json()["failed_paths"] == []
    assert (tmp_path / "IDENTITY.md").read_text(encoding="utf-8") == (
        DEFAULT_TEMPLATES_DIR / "IDENTITY.md"
    ).read_text(encoding="utf-8")
    assert not (tmp_path / ".IDENTITY.md.a1b2.tmp").exists()
