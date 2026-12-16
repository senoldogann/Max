"""Integration test: the attachment upload routes on the real app and store.

The shape follows the reports intake (docs/composer-attachments.md): the
client picks the id, so a retry is idempotent; the body is streamed to a
temporary file; the engine is the authority on every limit; and storage is a
private, flat ``attachments/<id>`` under the data dir.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.types import ASGIApp

from maxd.api import create_app
from maxd.attachments import limits
from maxd.attachments.names import encode_header_name
from maxd.attachments.prepare import prepare
from maxd.attachments.sniff import TEXT_MEDIA_TYPES
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.attachments import AttachmentStore, ConversationMissing
from support.attachments import jpeg, pdf, png, text_file, video


def _client(tmp_path: Path, token_name: str = "test") -> tuple[Settings, httpx.Client]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token(token_name)
    client = cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )
    return settings, client


def _conversation(client: httpx.Client) -> str:
    created = client.post("/v1/conversations", json={})
    assert created.status_code == 201
    return str(created.json()["id"])


def _root(data_dir: Path) -> Path:
    return data_dir / "attachments"


def _headers(conversation_id: str, name: str) -> dict[str, str]:
    return {
        "X-Max-Conversation-Id": conversation_id,
        "X-Max-Filename": encode_header_name(name),
    }


def _put(
    client: httpx.Client,
    conversation_id: str,
    data: bytes,
    name: str = "photo.jpg",
    key: str | None = None,
) -> httpx.Response:
    return client.put(
        f"/v1/attachments/{key or uuid4()}", content=data, headers=_headers(conversation_id, name)
    )


def test_upload_repeats_idempotently_and_returns_the_stripped_bytes(tmp_path: Path) -> None:
    settings, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        key = uuid4()
        original = jpeg(640, 480, metadata=True)
        created = _put(client, conversation, original, key=str(key))
        assert created.status_code == 201, created.text
        assert created.json() == {"id": str(key)}

        again = _put(client, conversation, original, key=str(key))
        assert again.status_code == 200
        conflict = _put(client, conversation, jpeg(8, 8, metadata=False), key=str(key))
        assert conflict.status_code == 409 and conflict.content == b""

        read = client.get(f"/v1/attachments/{key}")
        assert read.status_code == 200
        assert read.headers["content-type"] == "image/jpeg"
        assert read.headers["x-content-type-options"] == "nosniff"
        assert "filename*=UTF-8''photo.jpg" in read.headers["content-disposition"]
        assert b"GPS SECRET" not in read.content
        assert read.content.startswith(b"\xff\xd8")

        root = settings.data_dir / "attachments"
        assert root.stat().st_mode & 0o777 == 0o700
        assert (root / str(key)).stat().st_mode & 0o777 == 0o600


def test_delete_removes_an_unclaimed_upload_and_refuses_a_claimed_one(tmp_path: Path) -> None:
    _, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        key = uuid4()
        assert _put(client, conversation, pdf(1), "report.pdf", str(key)).status_code == 201
        removed = client.delete(f"/v1/attachments/{key}")
        assert removed.status_code == 204
        assert client.get(f"/v1/attachments/{key}").status_code == 404
        assert client.delete(f"/v1/attachments/{key}").status_code == 404

        claimed = uuid4()
        assert _put(client, conversation, pdf(1), "report.pdf", str(claimed)).status_code == 201
        posted = client.post(
            f"/v1/conversations/{conversation}/messages",
            json={"text": "read this", "attachment_ids": [str(claimed)]},
        )
        assert posted.status_code == 201
        refused = client.delete(f"/v1/attachments/{claimed}")
        assert refused.status_code == 409
        assert client.get(f"/v1/attachments/{claimed}").status_code == 200


def test_every_route_needs_a_device_token_on_both_listeners(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    client = cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )
    with client:
        conversation = _conversation(client)
        key = _put(client, conversation, png(4, 4, metadata=False), "shot.png")
        assert key.status_code == 201
        attachment_id = str(key.json()["id"])
        anonymous = cast(httpx.Client, TestClient(app))
        assert anonymous.get(f"/v1/attachments/{attachment_id}").status_code == 401
        tailnet = cast(
            httpx.Client,
            TestClient(
                cast("ASGIApp", app.state.tailnet_app),
                base_url=f"http://127.0.0.1:{settings.tailnet_port}",
                headers=dict(client.headers),
            ),
        )
        on_phone = tailnet.get(f"/v1/attachments/{attachment_id}")
        assert on_phone.status_code == 200
        assert on_phone.content.startswith(b"\x89PNG")


def test_an_upload_needs_its_chat_a_name_and_a_known_type(tmp_path: Path) -> None:
    _, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        key = uuid4()
        assert client.put(f"/v1/attachments/{key}", content=text_file("x")).status_code == 422
        assert (
            client.put(
                f"/v1/attachments/{key}",
                content=text_file("x"),
                headers={"X-Max-Filename": "notes.txt"},
            ).status_code
            == 422
        )
        assert _put(client, "no-such-chat", text_file("x"), "notes.txt").status_code == 404
        unsupported = _put(client, conversation, b"MZ\x90\x00\x00", "notes.txt")
        assert unsupported.status_code == 422
        # Task 672: coded unsupported_type, sentence kept beside it.
        assert unsupported.json()["detail"]["code"] == "unsupported_type"
        assert unsupported.json()["detail"]["error"]
        assert _put(client, conversation, b"hello", "notes.weird").status_code == 422
        assert client.put("/v1/attachments/not-a-uuid", content=b"x").status_code == 422


def test_an_oversized_body_answers_413_with_its_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("maxd.api.attachments.MAX_UPLOAD_BYTES", 64)
    _, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        too_big = _put(client, conversation, b"%PDF-" + b"0" * 200, "big.pdf")
        assert too_big.status_code == 413
        assert too_big.json()["detail"] == {
            "code": "attachment_too_large",
            "limit_bytes": 64,
        }
        stored = list((_root(tmp_path)).glob("*")) if _root(tmp_path).is_dir() else []
        assert stored == []


def test_an_image_over_the_longest_edge_answers_413(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("maxd.attachments.prepare.MAX_IMAGE_EDGE", 8)
    _, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        turned = _put(client, conversation, jpeg(64, 48, metadata=False))
        assert turned.status_code == 413
        assert turned.json()["detail"] == {
            "code": "attachment_image_too_large",
            "limit_pixels": 8,
            "width": 64,
            "height": 48,
        }


def test_a_pdf_over_the_page_limit_answers_413(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("maxd.attachments.prepare.MAX_PDF_PAGES", 2)
    _, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        pages = _put(client, conversation, pdf(5), "long.pdf")
        assert pages.status_code == 413
        assert pages.json()["detail"] == {
            "code": "attachment_too_many_pages",
            "pages": 5,
            "limit_pages": 2,
        }


def test_the_hourly_rate_and_the_disk_quota_refuse_a_new_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("maxd.store.attachments.MAX_UPLOADS_PER_HOUR", 1)
    _, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        assert _put(client, conversation, png(2, 2, metadata=False), "a.png").status_code == 201
        limited = _put(client, conversation, png(2, 2, metadata=False), "b.png")
        assert limited.status_code == 429

    monkeypatch.setattr("maxd.store.attachments.MAX_UPLOADS_PER_HOUR", 60)
    monkeypatch.setattr("maxd.store.attachments.MAX_STORED_BYTES", 1)
    full = _put(client, conversation, png(2, 2, metadata=False), "c.png")
    assert full.status_code == 507
    assert full.json()["detail"]["limit_bytes"] == 1


def test_the_version_answer_publishes_the_limits_the_engine_enforces(tmp_path: Path) -> None:
    """Task 248 step 1: the apps read the limits next to ``features``."""
    _, client = _client(tmp_path)
    with client:
        answer = client.get("/v1/version").json()
    assert "attachments" in answer["features"]
    assert answer["attachment_limits"] == {
        "max_per_message": limits.MAX_PER_MESSAGE,
        "max_message_bytes": limits.MAX_MESSAGE_BYTES,
        "max_message_pdf_pages": limits.MAX_MESSAGE_PDF_PAGES,
        "max_upload_bytes": limits.MAX_UPLOAD_BYTES,
        "image_max_edge_px": limits.MAX_IMAGE_EDGE,
        "image_max_bytes": limits.MAX_IMAGE_BYTES,
        "image_media_types": ["image/jpeg", "image/png"],
        "pdf_max_bytes": limits.MAX_PDF_BYTES,
        "pdf_max_pages": limits.MAX_PDF_PAGES,
        "text_max_bytes": limits.MAX_TEXT_BYTES,
        "text_suffixes": sorted(TEXT_MEDIA_TYPES),
        "video_max_bytes": limits.MAX_VIDEO_BYTES,
        "video_media_types": ["video/mp4", "video/quicktime"],
    }


def test_a_refused_or_repeated_upload_counts_against_the_hour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review L1: only a stored upload counted, so refused bodies looped freely."""
    monkeypatch.setattr("maxd.store.attachments.MAX_UPLOADS_PER_HOUR", 2)
    _, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        assert _put(client, conversation, b"MZ\x90\x00", "notes.txt").status_code == 422
        key = str(uuid4())
        assert _put(client, conversation, png(2, 2, False), "a.png", key).status_code == 201
        assert _put(client, conversation, png(2, 2, False), "a.png", key).status_code == 429


def test_an_upload_whose_chat_was_deleted_meanwhile_answers_404(tmp_path: Path) -> None:
    """Review L3: the insert failed on the foreign key with a bare IntegrityError."""
    settings, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        prepared = prepare(str(uuid4()), conversation, "a.png", png(2, 2, False), "0" * 64)
        assert client.delete(f"/v1/conversations/{conversation}").status_code == 204
        store = AttachmentStore(settings.database_path, settings.attachments_dir)
        with pytest.raises(ConversationMissing):
            _ = store.create(prepared, datetime.now(UTC))
        assert [path.name for path in settings.attachments_dir.iterdir()] == []


def test_a_video_uploads_claims_and_reads_back_as_stored(tmp_path: Path) -> None:
    """Task 574: upload, claim and GET for a video, like every other kind."""
    settings, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        key = uuid4()
        clip = video(b"qt  ", (b"qt  ",))
        created = _put(client, conversation, clip, "clip.mov", str(key))
        assert created.status_code == 201, created.text
        assert _put(client, conversation, clip, "clip.mov", str(key)).status_code == 200

        read = client.get(f"/v1/attachments/{key}")
        assert read.status_code == 200
        assert read.headers["content-type"] == "video/quicktime"
        assert read.headers["x-content-type-options"] == "nosniff"
        assert read.content == clip

        posted = client.post(
            f"/v1/conversations/{conversation}/messages",
            json={"text": "watch this", "attachment_ids": [str(key)]},
        )
        assert posted.status_code == 201, posted.text
        messages = client.get(f"/v1/conversations/{conversation}/messages").json()
        carried = messages[0]["attachments"]
        assert carried == [
            {
                "id": str(key),
                "kind": "video",
                "name": "clip.mov",
                "byte_size": len(clip),
                "width": None,
                "height": None,
            }
        ]
        assert client.delete(f"/v1/attachments/{key}").status_code == 409
        assert client.get(f"/v1/attachments/{key}").content == clip
    record = AttachmentStore(settings.database_path, settings.attachments_dir).get(str(key))
    assert record is not None and record.kind == "video"
    assert record.media_type == "video/quicktime" and record.message_id is not None


def test_a_renamed_video_and_a_fake_one_are_decided_by_bytes(tmp_path: Path) -> None:
    _, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        assert _put(client, conversation, video(), "notes.txt").status_code == 201
        assert _put(client, conversation, b"MZ\x90\x00\x03\x00", "clip.mp4").status_code == 422
        assert _put(client, conversation, video(b"zzzz"), "clip.mp4").status_code == 422


def test_a_video_over_its_limit_answers_413_with_that_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("maxd.attachments.prepare.MAX_VIDEO_BYTES", 32)
    _, client = _client(tmp_path)
    with client:
        conversation = _conversation(client)
        refused = _put(client, conversation, video() + b"\x00" * 64, "clip.mp4")
        assert refused.status_code == 413
        assert refused.json()["detail"] == {
            "code": "attachment_too_large",
            "limit_bytes": 32,
        }
