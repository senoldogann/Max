"""IDENTITY.md, SOUL.md and MEMORY.md in the data dir: seeded from ``defaults/``, read per run.

The copies in the data dir are the source of truth and the owner may edit
them while maxd runs, so seeding never overwrites an existing file and
:meth:`MemoryFiles.read` goes back to disk on every run. Agent writes go
through the same adapter and replace a file atomically, so a run never
reads a half-written identity, soul or memory file.
"""

import fcntl
import logging
import os
import re
import shutil
import tempfile
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from typing import Literal

from maxd.erase_generation import ERASE_GENERATION
from maxd.private_data import PRIVATE_FILE_MODE, ensure_private_data_dir

logger = logging.getLogger(__name__)

MEMORY_BUDGET_BYTES = 16 * 1024
#: IDENTITY.md is a few short lines read into every prompt; a larger write
#: is refused, never trimmed (review-423).
IDENTITY_MAX_BYTES = 8 * 1024

DEFAULT_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "defaults"

type MemoryFile = Literal["identity", "soul", "memory"]

_FILE_NAME_BY_KEY: dict[MemoryFile, str] = {
    "identity": "IDENTITY.md",
    "soul": "SOUL.md",
    "memory": "MEMORY.md",
}
_FILE_NAMES = tuple(_FILE_NAME_BY_KEY.values())

#: Serializes every read-check-replace of a memory file in this process. Tool
#: writes run on worker threads while the document API writes on the event
#: loop; without it an append could replace a revision it never read.
_WRITES = threading.Lock()


def default_memory_text(file: MemoryFile) -> str:
    """The shipped template text of one memory file, or "" when it is unreadable.

    Read through the package, not ``DEFAULT_TEMPLATES_DIR``: that plain path
    does not exist when maxd runs from a zipapp or a bundled app, which is
    how the daily ideas job met FileNotFoundError. A missing template is not
    an error here; ``ensure_seeded`` still fails loudly at startup.
    """
    resource = files("maxd").joinpath("defaults", _FILE_NAME_BY_KEY[file])
    try:
        return resource.read_text(encoding="utf-8")
    except OSError:
        return ""


#: How many hex digits of a file's SHA-256 name the revision a run read.
REVISION_LENGTH = 16


def revision_of(data: bytes) -> str:
    """The short revision of a memory file's bytes, as runs see it in the prompt."""
    return sha256(data).hexdigest()[:REVISION_LENGTH]


def normalize_trailing_newline(content: str) -> str:
    """Return ``content`` ending in exactly one newline; empty stays empty."""
    stripped = content.rstrip("\r\n")
    return f"{stripped}\n" if stripped else ""


def append_bullet_line(existing: str, text: str) -> str:
    """Return ``existing`` plus ``text`` as one Markdown bullet line.

    Whitespace in ``text`` collapses to single spaces, so a multi-line
    note still lands as a single bullet, and a leading ``- `` the caller
    already wrote is not doubled. Existing content is kept as it is,
    apart from the newline that separates it from the new bullet.
    """
    line = " ".join(text.split()).removeprefix("- ")
    if not line:
        raise ValueError("a memory bullet needs text")
    bullet = f"- {line}\n"
    if not existing:
        return bullet
    separator = "" if existing.endswith("\n") else "\n"
    return f"{existing}{separator}{bullet}"


#: The Name line of IDENTITY.md, with or without its list marker.
_NAME_LINE = re.compile(r"^(?P<prefix>\s*(?:[-*]\s*)?\*\*Name:\*\*)\s*(?P<value>.*?)\s*$")


def identity_name(content: str) -> str | None:
    """The filled Name of IDENTITY.md, or None while it is a placeholder.

    The template seeds the name the apps used to hardcode, so a fresh
    or upgraded install reads that name from the file; an owner edit
    that blanks the line or leaves the template's placeholder reads
    as no name, and callers fall back instead of showing raw markup.
    """
    for line in content.splitlines():
        match = _NAME_LINE.match(line)
        if match is None:
            continue
        value = match.group("value").strip("*_` ")
        if value and not (value.startswith("(") and value.endswith(")")):
            return value
        return None
    return None


def with_identity_name(content: str, name: str) -> str:
    """``content`` with its Name line set to ``name``, added when missing.

    Only that line changes; the rest of the owner's file is kept as
    written, so the profile's rename and the file stay one source.
    """
    lines = content.splitlines()
    for index, line in enumerate(lines):
        match = _NAME_LINE.match(line)
        if match is not None:
            lines[index] = f"{match.group('prefix')} {name.strip()}"
            return "\n".join(lines) + "\n"
    return normalize_trailing_newline(content) + f"- **Name:** {name.strip()}\n"


def _keep_nothing(_replaced: bytes) -> None:
    """A replace that keeps no copy of what it replaced."""


@dataclass(frozen=True, slots=True)
class MemoryContents:
    """The current text of the owner's IDENTITY.md, SOUL.md and MEMORY.md,
    with the revision of each, so a later agent write can prove what it read."""

    soul: str
    memory: str
    soul_revision: str
    memory_revision: str
    identity: str = ""
    identity_revision: str = ""


@dataclass(frozen=True, slots=True)
class MemorySnapshot:
    data: bytes
    updated_at: datetime

    @property
    def sha256(self) -> str:
        return sha256(self.data).hexdigest()

    @property
    def revision(self) -> str:
        return revision_of(self.data)


class MemoryChangedError(Exception):
    """The snapshot no longer matches the file committed by the owner or Max."""

    def __init__(self, current_sha256: str) -> None:
        super().__init__("The memory file changed.")
        self.current_sha256 = current_sha256


class MemoryFiles:
    """Adapter over the owner's IDENTITY.md, SOUL.md and MEMORY.md in the data dir."""

    def __init__(self, data_dir: Path, templates_dir: Path) -> None:
        self._data_dir = data_dir
        self._templates_dir = templates_dir

    @property
    def data_dir(self) -> Path:
        return self._data_dir

    def ensure_seeded(self) -> None:
        """Copy each template into the data dir only when the file is missing.

        A missing template is a startup error naming its path; there is no
        fallback content. Existing files keep the owner's content; their mode
        is tightened to 0600 either way.
        """
        for name in _FILE_NAMES:
            template = self._templates_dir / name
            if not template.is_file():
                raise FileNotFoundError(f"memory template is missing: {template}")
        ensure_private_data_dir(self._data_dir)
        for name in _FILE_NAMES:
            target = self._data_dir / name
            if not target.exists():
                shutil.copyfile(self._templates_dir / name, target)
            if not target.is_symlink():
                target.chmod(PRIVATE_FILE_MODE)

    def read(self) -> MemoryContents:
        """Read the three files from disk, warning when MEMORY.md or IDENTITY.md
        is over its budget (only the prompt copy is cut)."""
        identity_bytes = self._read_warning_over("IDENTITY.md", IDENTITY_MAX_BYTES)
        soul_bytes = (self._data_dir / "SOUL.md").read_bytes()
        memory_bytes = self._read_warning_over("MEMORY.md", MEMORY_BUDGET_BYTES)
        return MemoryContents(
            soul=soul_bytes.decode("utf-8"),
            memory=memory_bytes.decode("utf-8"),
            soul_revision=revision_of(soul_bytes),
            memory_revision=revision_of(memory_bytes),
            identity=identity_bytes.decode("utf-8"),
            identity_revision=revision_of(identity_bytes),
        )

    def _read_warning_over(self, name: str, budget: int) -> bytes:
        """One file's bytes, with ``memory_file_over_budget`` logged past ``budget``."""
        path = self._data_dir / name
        data = path.read_bytes()
        if len(data) > budget:
            logger.warning(
                "memory_file_over_budget",
                extra={"path": str(path), "memory_bytes": len(data), "budget_bytes": budget},
            )
        return data

    def snapshot(self, file: MemoryFile) -> MemorySnapshot:
        """Read content and modification time from one open file."""
        with (self._data_dir / _FILE_NAME_BY_KEY[file]).open("rb") as handle:
            data = handle.read()
            updated_at = datetime.fromtimestamp(os.fstat(handle.fileno()).st_mtime, UTC)
        return MemorySnapshot(data, updated_at)

    def write_if_current(
        self, file: MemoryFile, content: str, base_sha256: str, read_at: int | None = None
    ) -> MemorySnapshot:
        """Replace only the reviewed revision; check again immediately before replace."""
        return self.replace_if_current(file, content, base_sha256, _keep_nothing, read_at)

    def replace_if_current(
        self,
        file: MemoryFile,
        content: str,
        base_sha256: str,
        keep: Callable[[bytes], None],
        read_at: int | None = None,
    ) -> MemorySnapshot:
        """Like :meth:`write_if_current`, and hand the replaced bytes to ``keep``
        after the last check passed, right before the replace: a write whose
        check fails never reaches ``keep``. ``read_at`` is as in :meth:`locked`:
        the template the erase reseeds matches an unedited base, so the hash
        alone guards nothing (recheck-386-r2, fix 2)."""
        path = self._data_dir / _FILE_NAME_BY_KEY[file]

        def check_revision() -> bytes:
            current = self.snapshot(file)
            if current.sha256 != base_sha256:
                raise MemoryChangedError(current.sha256)
            return current.data

        def check_and_keep() -> None:
            keep(check_revision())

        with _WRITES:
            if ERASE_GENERATION.moved_since(read_at):
                raise MemoryChangedError(self.snapshot(file).sha256)
            _ = check_revision()
            _ = self._write_atomically(path, normalize_trailing_newline(content), check_and_keep)
            return self.snapshot(file)

    @contextmanager
    def locked(self, read_at: int | None = None, file: MemoryFile = "memory") -> Generator[None]:
        """Hold the process-wide memory write lock across a whole write:
        reconcile, checks, backup, pending rows, replace, commit.

        ``read_at`` is the erase generation when the writer read ``file``;
        a write read before an owner erase is refused as changed, so a run
        stopped by the erase cannot bring back what it read (review-386).
        """
        with _WRITES:
            if ERASE_GENERATION.moved_since(read_at):
                raise MemoryChangedError(self.snapshot(file).sha256)
            yield

    def replace_locked(
        self, file: MemoryFile, content: str, check: Callable[[], None] | None = None
    ) -> MemorySnapshot:
        """Replace one file atomically; the caller holds :meth:`locked`.

        ``check`` runs after staging, immediately before the replace, so an
        edit made outside Max while the new text was staged is caught.
        """
        path = self._data_dir / _FILE_NAME_BY_KEY[file]
        _ = self._write_atomically(path, normalize_trailing_newline(content), check)
        return self.snapshot(file)

    def write(self, file: MemoryFile, content: str) -> int:
        """Replace one memory file atomically; return its size in bytes."""
        path = self._data_dir / _FILE_NAME_BY_KEY[file]
        with _WRITES:
            return self._write_atomically(path, normalize_trailing_newline(content), None)

    def append_memory(self, text: str) -> MemorySnapshot:
        """Append a bullet to MEMORY.md atomically; return the file as written,
        read under the same lock, so its revision is this append's own."""
        path = self._data_dir / _FILE_NAME_BY_KEY["memory"]
        with _WRITES:
            existing = path.read_text(encoding="utf-8") if path.exists() else ""
            _ = self._write_atomically(path, append_bullet_line(existing, text), None)
            return self.snapshot("memory")

    def _write_atomically(
        self, path: Path, content: str, before_replace: Callable[[], None] | None
    ) -> int:
        ensure_private_data_dir(self._data_dir)
        descriptor, temp_name = tempfile.mkstemp(
            dir=self._data_dir, prefix=f".{path.name}.", suffix=".tmp"
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                _ = handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            temp_path.chmod(PRIVATE_FILE_MODE)
            if before_replace is not None:
                before_replace()
            os.replace(temp_path, path)
            self._fsync_directory()
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise
        return len(content.encode("utf-8"))

    def _fsync_directory(self) -> None:
        """Make the replace itself durable before the caller commits.

        The file's bytes were fsynced before the replace; the rename
        needs the directory synced too, with F_FULLFSYNC where the
        platform has it (macOS) and a plain fsync elsewhere. A failure
        here is logged, not raised: the file has landed, and failing
        the write would invite a duplicate retry.
        """
        try:
            descriptor = os.open(self._data_dir, os.O_RDONLY)
        except OSError as error:
            logger.warning("memory_directory_fsync_failed", extra={"error": type(error).__name__})
            return
        try:
            if hasattr(fcntl, "F_FULLFSYNC"):
                fcntl.fcntl(descriptor, fcntl.F_FULLFSYNC)
            else:
                os.fsync(descriptor)
        except OSError as error:
            logger.warning("memory_directory_fsync_failed", extra={"error": type(error).__name__})
        finally:
            os.close(descriptor)
