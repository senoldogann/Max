"""Task 247, connector preflight: docs described capabilities but none existed."""

from dataclasses import asdict

import pytest

from maxd.connectors.google_manifest import (
    GOOGLE_READ_CAPABILITIES,
    DriveMetadataError,
    project_drive_metadata,
)


def test_dormant_manifest_lists_only_reviewed_operations_and_scopes() -> None:
    assert [
        (entry.operation, entry.service_scope, entry.selection, entry.fields, entry.max_chars)
        for entry in GOOGLE_READ_CAPABILITIES
    ] == [
        (
            "gmail_thread_read",
            "https://www.googleapis.com/auth/gmail.readonly",
            "owner_selected_thread",
            ("plain_text",),
            None,
        ),
        (
            "drive_file_metadata",
            "https://www.googleapis.com/auth/drive.file",
            "owner_picked_file",
            ("name", "mime_type", "modified_time", "size"),
            None,
        ),
        (
            "docs_excerpt",
            "https://www.googleapis.com/auth/drive.file",
            "owner_picked_file",
            ("excerpt",),
            8_000,
        ),
    ]
    assert {entry.provider for entry in GOOGLE_READ_CAPABILITIES} == {"claude-subscription"}


def _fake_metadata() -> dict[str, object]:
    return {
        "name": "<b>Synthetic&#x200B; note</b>\x00",
        "mimeType": "text/plain",
        "modifiedTime": "2026-01-02T03:04:05.123Z",
        "size": "64",
        "owners": [{"emailAddress": "fixture@example.invalid"}],
        "webViewLink": "https://fixture.invalid/internal",
        "description": "Untrusted fixture contents",
    }


def test_drive_fixture_projects_only_fixed_fields() -> None:
    metadata = project_drive_metadata(_fake_metadata())
    assert asdict(metadata) == {
        "name": "Synthetic note",
        "mime_type": "text/plain",
        "modified_time": "2026-01-02T03:04:05.123Z",
        "size": 64,
    }
    assert "Synthetic note" not in repr(metadata)


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "&#x2028;", "&#x2029;"])
def test_title_line_separators_become_spaces(separator: str) -> None:
    response = _fake_metadata()
    response["name"] = f"Synthetic{separator}note"
    assert project_drive_metadata(response).name == "Synthetic note"


@pytest.mark.parametrize("offset", ["Z", "+00:00", "+01:59", "+23:59", "-23:59"])
def test_valid_time_offsets_are_preserved(offset: str) -> None:
    response = _fake_metadata()
    timestamp = f"2026-01-02T03:04:05{offset}"
    response["modifiedTime"] = timestamp
    assert project_drive_metadata(response).modified_time == timestamp


def test_missing_size_is_not_zero() -> None:
    response = _fake_metadata()
    del response["size"]
    assert project_drive_metadata(response).size is None
    response["size"] = "0"
    assert project_drive_metadata(response).size == 0


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("mimeType", "application/vnd.google-apps.folder"),
        ("mimeType", "APPLICATION/VND.GOOGLE-APPS.SHORTCUT"),
        ("mimeType", "application/vnd.google-apps.drive-sdk"),
        ("mimeType", "fixture@example.invalid"),
        ("modifiedTime", "2026-02-31T03:04:05Z"),
        ("modifiedTime", "2026-01-02T03:04:05"),
        ("modifiedTime", "2026-01-02T03:04:05+01:60"),
        ("modifiedTime", "2026-01-02T03:04:05+00:99"),
        ("modifiedTime", "2026-01-02T03:04:05-01:60"),
        ("modifiedTime", "2026-01-02T03:04:05+24:00"),
        ("name", {"raw": "fixture@example.invalid"}),
        ("name", "<b></b>"),
        ("name", "x" * 256),
        ("name", "x" * 1025),
        ("size", -1),
        ("size", None),
        ("size", "-1"),
        ("size", "9223372036854775808"),
        ("size", "9" * 100),
    ],
)
def test_malformed_or_nonfile_fixture_is_rejected_without_leak(key: str, value: object) -> None:
    response = _fake_metadata()
    response[key] = value
    with pytest.raises(DriveMetadataError) as error:
        project_drive_metadata(response)
    assert str(error.value) == "Invalid Google Drive file metadata."
