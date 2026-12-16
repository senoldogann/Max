"""The owner's data as one zip archive, built in memory from plain values.

Everything here is pure: the route reads the store and the memory files,
hands the values in, and gets the archive bytes back. Nothing touches the
filesystem, so the shape is tested without a data dir.
"""

import io
import json
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath

from maxd.json_types import JsonObject, JsonValue

#: The archive's name stem; the apps show the whole name.
ARCHIVE_STEM = "max-export"
#: The first manifest entry names the format so a later reader can adapt.
ARCHIVE_FORMAT = "max-export-1"

_README = """\
This archive holds your chats, memory, goals, schedules and settings from
Max on your Mac, plus any imported Chrome history. Saved skills, ideas,
attachments, drawn pictures, browser actions and problem reports are not in it;
an erase removes those too.

manifest.json      what this file is and when Max made it
chats.json         every chat and its messages
memory/IDENTITY.md who Max is: its name, character, vibe and emoji
memory/SOUL.md     the character Max works from
memory/MEMORY.md   what Max remembers about you
schedules.json     your goals and scheduled work
settings.json      the settings Max runs with
chrome-history.json  the imported Chrome history rows, if any

The archive holds your words and nothing else: no keys, no tokens, no
password and no copy of the database. Keep it somewhere you trust.
"""


@dataclass(frozen=True, slots=True)
class ExportData:
    """The values one export writes, already read from the store and the files."""

    exported_at: datetime
    engine_version: str
    chats: list[JsonValue]
    soul: str
    memory: str
    identity: str
    goals: list[JsonValue]
    schedules: list[JsonValue]
    settings: JsonObject
    chrome_history: list[JsonValue]


def archive_file_name(exported_at: datetime) -> str:
    """The download's name, with the moment it was made, in UTC."""
    stamp = exported_at.strftime("%Y%m%d-%H%M%S")
    return f"{ARCHIVE_STEM}-{stamp}.zip"


def _json_bytes(value: JsonValue) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _entry(name: str, data: bytes, modified: datetime) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(str(PurePosixPath(name)), date_time=modified.timetuple()[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o600 << 16
    return info


def build_export_archive(data: ExportData) -> bytes:
    """One zip holding the manifest, the chats, the memory, the schedules and the settings."""
    manifest: JsonObject = {
        "format": ARCHIVE_FORMAT,
        "exported_at": data.exported_at.isoformat(),
        "engine_version": data.engine_version,
    }
    files: tuple[tuple[str, bytes], ...] = (
        ("manifest.json", _json_bytes(manifest)),
        ("README.txt", _README.encode("utf-8")),
        ("chats.json", _json_bytes(data.chats)),
        ("memory/IDENTITY.md", data.identity.encode("utf-8")),
        ("memory/SOUL.md", data.soul.encode("utf-8")),
        ("memory/MEMORY.md", data.memory.encode("utf-8")),
        ("schedules.json", _json_bytes({"goals": data.goals, "schedules": data.schedules})),
        ("settings.json", _json_bytes(data.settings)),
        ("chrome-history.json", _json_bytes(data.chrome_history)),
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files:
            archive.writestr(_entry(name, content, data.exported_at), content)
    return buffer.getvalue()
