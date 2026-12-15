"""Private, run-owned artifact publications. The device API accepts IDs, never paths."""

import logging
import os
import sqlite3
import stat
from contextlib import ExitStack, closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from maxd.browser.driver.files_logic import MAX_DOWNLOAD_BYTES, is_safe_run_id
from maxd.settings import Settings
from maxd.store.db import connect_existing

_LOG = logging.getLogger(__name__)

ArtifactKind = Literal["downloads", "outputs"]
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


@dataclass(frozen=True, slots=True)
class OpenArtifact:
    fd: int
    name: str
    size: int


def _safe_leaf(name: str) -> bool:
    return (
        bool(name)
        and not name.startswith(".")
        and len(name.encode("utf-8", errors="replace")) <= 255
        and not any(ch in "/\\:" or ord(ch) < 32 or ord(ch) == 127 for ch in name)
    )


def _identity(info: os.stat_result) -> str:
    # No ctime: a metadata-only change (chmod, xattr, backup tools) must not orphan the ID.
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}"


def _eligible(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= MAX_DOWNLOAD_BYTES


def _open_leaf(root: Path, run_id: str, kind: ArtifactKind, name: str) -> int | None:
    if not is_safe_run_id(run_id) or kind not in ("downloads", "outputs") or not _safe_leaf(name):
        return None
    # All untrusted components are opened relative to held directories. Walk the
    # absolute trusted anchor the same way, without following a swapped ancestor.
    try:
        with ExitStack() as stack:
            parent = os.open(root.anchor, _DIRECTORY)
            stack.callback(os.close, parent)
            for component in (*root.parts[1:], run_id, kind):
                parent = os.open(component, _DIRECTORY, dir_fd=parent)
                stack.callback(os.close, parent)
            # Refuse special files before opening them, then verify the held file too.
            before = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if _eligible(before):
                return os.open(name, _FILE, dir_fd=parent)
    except OSError:
        return None
    return None


class ArtifactStore:
    """Issue durable IDs only from a producer which finished a run-owned file."""

    def __init__(self, settings: Settings) -> None:
        self._database = settings.database_path
        root = settings.runs_dir
        # The platform may symlink a trusted ancestor (e.g. /var on macOS).
        # The data, runs, run, and kind directories themselves must be real.
        self._root = root.parent.parent.resolve() / root.parent.name / root.name

    def publish_download(self, run_id: str, name: str) -> str | None:
        """Register a completed copy from Max's browser download producer."""
        return self._publish(run_id, "downloads", name)

    def publish_output(self, run_id: str, name: str) -> str | None:
        """Register a completed Max output, not an existing file from the workspace."""
        return self._publish(run_id, "outputs", name)

    def _publish(self, run_id: str, kind: ArtifactKind, name: str) -> str | None:
        fd = _open_leaf(self._root, run_id, kind, name)
        if fd is None:
            return None
        try:
            info = os.fstat(fd)
            if not _eligible(info):
                return None
            identifier = uuid4().hex
            with closing(connect_existing(self._database)) as connection, connection:
                connection.execute(
                    "INSERT INTO run_artifacts (id, run_id, kind, name, identity)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (identifier, run_id, kind, name, _identity(info)),
                )
            return identifier
        except sqlite3.IntegrityError:
            # The run may already have been deleted. Never create a dangling ID.
            return None
        except (OSError, sqlite3.Error):
            # Serving is optional; a publication failure does not lose the saved download.
            _LOG.warning("run_artifact_publication_failed")
            return None
        finally:
            os.close(fd)

    def open(self, run_id: str, artifact_id: str) -> OpenArtifact | None:
        """Open this exact registered file, or return missing without a path leak."""
        with closing(connect_existing(self._database)) as connection:
            row = cast(
                tuple[ArtifactKind, str, str] | None,
                connection.execute(
                    "SELECT kind, name, identity FROM run_artifacts WHERE id = ? AND run_id = ?",
                    (artifact_id, run_id),
                ).fetchone(),
            )
        if row is None:
            return None
        kind, name, identity = row
        fd = _open_leaf(self._root, run_id, kind, name)
        if fd is None:
            return None
        try:
            info = os.fstat(fd)
            if _eligible(info) and _identity(info) == identity:
                return OpenArtifact(fd, name, info.st_size)
        except OSError:
            pass
        os.close(fd)
        return None
