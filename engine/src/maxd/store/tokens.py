"""Device tokens, stored only as SHA-256 hashes."""

import hashlib
import hmac
import secrets
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.store.db import connect, initialize_database


def hash_token(token: str) -> str:
    """Hash a device token for storage and comparison."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class DeviceTokenStore:
    """The devices table in the engine SQLite store."""

    database_path: Path

    def initialize(self) -> None:
        """Create the store and apply migrations if needed."""
        initialize_database(self.database_path)

    def create_device_token(self, name: str) -> str:
        """Create a device token; the plaintext is returned only here."""
        self.initialize()
        token = secrets.token_urlsafe(32)
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "INSERT INTO devices (name, token_hash, created_at) VALUES (?, ?, ?)",
                (name, hash_token(token), datetime.now(UTC).isoformat()),
            )
        return token

    def verify(self, token: str) -> bool:
        return self.device_id(token) is not None

    def device_id(self, token: str) -> int | None:
        """Resolve a credential by comparing it against every active device."""
        if not token:
            return None
        candidate = hash_token(token)
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[int, str]]",
                connection.execute(
                    "SELECT id, token_hash FROM devices WHERE revoked_at IS NULL"
                ).fetchall(),
            )
        matched: int | None = None
        for device_id, stored_hash in rows:
            if hmac.compare_digest(stored_hash, candidate):
                matched = device_id
        return matched
