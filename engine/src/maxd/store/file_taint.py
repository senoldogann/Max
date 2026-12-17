"""Files a tainted conversation wrote in the Max workspace (task 322, migration 23).

A row names a file by device and inode, the identity a rename keeps and a
whole-file replace changes. A conversation that reads a marked file is
tainted. Lookups go by inode alone: a volume's device number can change
across restarts, and a false match only taints more. A whole-file
write by an untainted conversation clears the file:
its temp file may reuse the freed inode of an earlier marked file
(task 948), so the clean stamp deletes any row for the new file's own
device and inode instead of assuming the number is fresh. A row on
another device is kept: that file may still be live, and losing its
mark would untaint marked text, while keeping it only taints more.
"""

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.store.db import connect, initialize_database


@dataclass(frozen=True, slots=True)
class FileIdentity:
    """A file as the volume names it: the device and inode of an open file."""

    device: int
    inode: int


@dataclass(frozen=True, slots=True)
class FileTaintStore:
    """The ``tainted_files`` table in the engine SQLite store. Every method blocks."""

    database_path: Path

    def mark(self, identity: FileIdentity, path: Path) -> None:
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "INSERT OR REPLACE INTO tainted_files (device, inode, path, marked_at)"
                " VALUES (?, ?, ?, ?)",
                (identity.device, identity.inode, str(path), datetime.now(UTC).isoformat()),
            )

    def clear(self, identity: FileIdentity) -> None:
        """Drop the row for ``identity``; a clean write took that inode over."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "DELETE FROM tainted_files WHERE device = ? AND inode = ?",
                (identity.device, identity.inode),
            )

    def any_marked(self, identities: tuple[FileIdentity, ...]) -> bool:
        """Whether any of ``identities`` was written by a tainted conversation."""
        if not identities:
            return False
        initialize_database(self.database_path)
        inodes = sorted({identity.inode for identity in identities})
        placeholders = ", ".join("?" for _ in inodes)
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "tuple[int] | None",
                connection.execute(
                    f"SELECT 1 FROM tainted_files WHERE inode IN ({placeholders}) LIMIT 1",
                    inodes,
                ).fetchone(),
            )
        return row is not None
