"""Private recovery copies of the memory files, and scrubbing a forget.

A backup is due only before a review, an owner save, an op that
normalizes a tail-less line, a tidy and an IDENTITY.md or SOUL.md write; ``back_up``
keeps the ten latest copies plus the newest of each of the last seven
local days. That retention has no age limit, so a forgotten line would
sit in a backup forever: a forget therefore scrubs every backup
holding the line before the write lands, rewriting the copy without
the lines that carry the forgotten text.
"""

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from maxd.memory.entries import parse, split_lines
from maxd.memory.entry_content import text_hash
from maxd.memory.files import MemoryFile

#: Private copies kept per file in ``BACKUP_DIR_NAME`` under the data dir:
#: the ten latest, plus the newest copy of each of the last seven local days.
BACKUP_LIMIT = 10
BACKUP_DAILY_DAYS = 7
BACKUP_DIR_NAME = "memory-backups"
_BACKUP_STEM: dict[MemoryFile, str] = {"identity": "IDENTITY", "soul": "SOUL", "memory": "MEMORY"}


def _backup_files(directory: Path, file: MemoryFile) -> list[Path]:
    return sorted(directory.glob(f"{_BACKUP_STEM[file]}-????????T??????.??????Z.md"))


def back_up(directory: Path, file: MemoryFile, snapshot: bytes, now: datetime) -> None:
    """Keep a private copy of one file's ``snapshot``; the latest
    ``BACKUP_LIMIT`` copies stay, plus the newest of each of the last
    ``BACKUP_DAILY_DAYS`` local days (``now`` carries the local zone).

    A snapshot equal to the newest copy is not copied again, so repeated
    writes cannot rotate distinct older copies out with duplicates. Two
    copies in the same microsecond take the next free name, so a quick second
    write is never refused for its backup's name.
    """
    directory.mkdir(mode=0o700, exist_ok=True)
    stem = _BACKUP_STEM[file]
    existing = _backup_files(directory, file)
    if existing and existing[-1].read_bytes() == snapshot:
        return
    stamp = now.astimezone(UTC)
    while True:
        destination = directory / f"{stem}-{stamp.strftime('%Y%m%dT%H%M%S.%fZ')}.md"
        try:
            descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError:
            stamp += timedelta(microseconds=1)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            _ = handle.write(snapshot)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    backups = _backup_files(directory, file)
    keep = set(backups[-BACKUP_LIMIT:])
    zone = now.tzinfo or UTC
    today = now.astimezone(zone).date()
    newest_by_day: dict[date, Path] = {}
    for backup in backups:
        try:
            stamp = datetime.strptime(backup.name[len(stem) + 1 : -3], "%Y%m%dT%H%M%S.%fZ").replace(
                tzinfo=UTC
            )
        except ValueError:
            continue
        day = stamp.astimezone(zone).date()
        if 0 <= (today - day).days < BACKUP_DAILY_DAYS:
            newest_by_day[day] = backup
    keep.update(newest_by_day.values())
    for old in backups:
        if old not in keep:
            old.unlink()


def _scrubbed(text: str, forgotten_texts: tuple[str, ...], forgotten_keys: frozenset[str]) -> str:
    """``text`` without every line carrying a forgotten text or key."""
    hashes = {text_hash(forgotten) for forgotten in forgotten_texts}
    entries = parse(text).entries
    keyed = {entry.line for entry in entries if not entry.derived}
    gone = {
        entry.line
        for entry in entries
        if entry.key in forgotten_keys or text_hash(entry.text) in hashes
    }
    # The substring and bare-line tests read only lines that are not
    # keyed entries: an entry line goes by its key or its whole text,
    # never because another entry's text contains a forgotten one
    # (task 543 review, round 3).
    return "".join(
        line
        for index, line in enumerate(split_lines(text))
        if index not in gone
        and (
            index in keyed
            or (
                not any(forgotten in line for forgotten in forgotten_texts)
                and text_hash(line.strip().removeprefix("- ")) not in hashes
            )
        )
    )


def scrub_backups(
    directory: Path,
    forgotten_texts: tuple[str, ...],
    forgotten_keys: frozenset[str] = frozenset(),
) -> None:
    """Rewrite every MEMORY.md backup without the forgotten lines.

    An entry line goes when it is under a forgotten key or its text
    hashes as a forgotten text; any other line goes when it carries a
    forgotten text as a substring or hashes as one: these are recovery copies, and the
    owner's forget outranks keeping them whole. The caller passes every
    version of the key history still holds, so an older version a
    backup kept goes too (task 543 review, round 2). A backup left empty
    is dropped. Runs before the forget's file replace, so a failure here
    fails the write before anything landed rather than after.
    """
    forgotten_texts = tuple(text for text in forgotten_texts if text)
    if not (forgotten_texts or forgotten_keys) or not directory.is_dir():
        return
    for backup in _backup_files(directory, "memory"):
        raw = backup.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            if any(forgotten.encode("utf-8") in raw for forgotten in forgotten_texts):
                backup.unlink()
            continue
        scrubbed = _scrubbed(text, forgotten_texts, forgotten_keys)
        if scrubbed == text:
            continue
        if not scrubbed.strip():
            backup.unlink()
            continue
        with backup.open("r+b") as handle:
            handle.seek(0)
            _ = handle.write(scrubbed.encode("utf-8"))
            handle.truncate()
            handle.flush()
            os.fsync(handle.fileno())
