"""The counts the privacy page shows in plain words.

One read-only connection over the store plus the two memory files; no writes.
"""

from contextlib import closing
from dataclasses import dataclass

from maxd.memory.files import MemoryFiles
from maxd.settings import Settings
from maxd.store.db import connect
from maxd.store.device_status import ACTIVE_SQL


@dataclass(frozen=True, slots=True)
class PrivacySummary:
    """What Max keeps on this Mac, as counts and sizes."""

    conversations: int
    messages: int
    goals: int
    schedules: int
    paired_devices: int
    memory_bytes: int


def _one(connection_sql: str, settings: Settings) -> int:
    """One ``COUNT(*)`` as an integer."""
    with closing(connect(settings.database_path)) as connection:
        row = connection.execute(connection_sql).fetchone()
    return int(row[0])


def read_privacy_summary(settings: Settings, files: MemoryFiles) -> PrivacySummary:
    """Count every row and byte the privacy page names."""
    contents = files.read()
    return PrivacySummary(
        conversations=_one("SELECT COUNT(*) FROM conversations", settings),
        messages=_one("SELECT COUNT(*) FROM messages", settings),
        goals=_one("SELECT COUNT(*) FROM goals", settings),
        schedules=_one("SELECT COUNT(*) FROM schedules", settings),
        paired_devices=_one(
            f"SELECT COUNT(*) FROM devices WHERE kind='paired' AND {ACTIVE_SQL}",
            settings,
        ),
        memory_bytes=sum(
            len(text.encode("utf-8"))
            for text in (contents.identity, contents.soul, contents.memory)
        ),
    )
