"""The export archive: one zip, built from values, with no side effects."""

import io
import json
import zipfile
from datetime import UTC, datetime
from typing import cast

from maxd.json_types import JsonObject
from maxd.privacy.archive import (
    ARCHIVE_FORMAT,
    ExportData,
    archive_file_name,
    build_export_archive,
)
from maxd.privacy.erase import confirms_erase

_EXPORTED_AT = datetime(2026, 12, 13, 9, 30, 5, tzinfo=UTC)


def _data() -> ExportData:
    return ExportData(
        exported_at=_EXPORTED_AT,
        engine_version="0.1.0",
        chats=[
            {
                "id": "chat-1",
                "title": "Çay molası",
                "created_at": "2026-12-13T09:00:00+00:00",
                "approval_mode": "full_auto",
                "origin": "chat",
                "messages": [
                    {
                        "id": "message-1",
                        "role": "user",
                        "text": "Bugün ne var?",
                        "created_at": "2026-12-13T09:00:01+00:00",
                    }
                ],
            }
        ],
        soul="Soul text\n",
        memory="Memory text\n",
        identity="Identity text\n",
        goals=[],
        schedules=[],
        settings={"provider": "claude-subscription", "tailnet_port": 8771},
        chrome_history=[
            {
                "url": "https://example.com/a",
                "title": "Example",
                "last_visited_at": "2026-12-12T09:00:00+00:00",
                "visit_count": 2,
                "imported_at": "2026-12-13T09:00:00+00:00",
                "source_profile": "Default",
            }
        ],
    )


def _entries(archive: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(archive)) as opened:
        return {name: opened.read(name).decode("utf-8") for name in opened.namelist()}


def test_archive_holds_every_exported_part() -> None:
    entries = _entries(build_export_archive(_data()))
    assert list(entries) == [
        "manifest.json",
        "README.txt",
        "chats.json",
        "memory/IDENTITY.md",
        "memory/SOUL.md",
        "memory/MEMORY.md",
        "schedules.json",
        "settings.json",
        "chrome-history.json",
    ]
    manifest = cast(JsonObject, json.loads(entries["manifest.json"]))
    assert manifest == {
        "format": ARCHIVE_FORMAT,
        "exported_at": _EXPORTED_AT.isoformat(),
        "engine_version": "0.1.0",
    }
    chats = cast(list[JsonObject], json.loads(entries["chats.json"]))
    assert chats[0]["title"] == "Çay molası"
    messages = cast(list[JsonObject], chats[0]["messages"])
    assert messages[0]["text"] == "Bugün ne var?"
    assert entries["memory/IDENTITY.md"] == "Identity text\n"
    assert entries["memory/SOUL.md"] == "Soul text\n"
    assert entries["memory/MEMORY.md"] == "Memory text\n"
    schedules = cast(JsonObject, json.loads(entries["schedules.json"]))
    assert schedules == {"goals": [], "schedules": []}
    settings = cast(JsonObject, json.loads(entries["settings.json"]))
    assert settings["provider"] == "claude-subscription"
    history = cast(list[JsonObject], json.loads(entries["chrome-history.json"]))
    assert history[0]["url"] == "https://example.com/a"
    assert history[0]["visit_count"] == 2
    # review-386 finding 12: it claimed "everything Max keeps", which the
    # archive is not; it now names what it leaves out.
    assert "everything Max keeps" not in entries["README.txt"]
    readme = " ".join(entries["README.txt"].split())
    assert (
        "Saved skills, ideas, attachments, drawn pictures, browser actions"
        " and problem reports are not in it"
    ) in readme
    assert "plus any imported Chrome history" in readme


def test_archive_is_byte_identical_for_the_same_values() -> None:
    assert build_export_archive(_data()) == build_export_archive(_data())


def test_archive_file_name_names_the_moment_in_utc() -> None:
    assert archive_file_name(_EXPORTED_AT) == "max-export-20261213-093005.zip"


def test_confirm_word_is_the_typed_word_only() -> None:
    assert confirms_erase("erase") is True
    assert confirms_erase("  Erase \n") is True
    assert confirms_erase("ERASE") is True
    for other in ("", "erased", "erase everything", "sil", "eras"):
        assert confirms_erase(other) is False, other
