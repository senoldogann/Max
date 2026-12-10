"""Engine settings."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Self

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8770


def _default_data_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "Max"


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings for maxd."""

    data_dir: Path = field(default_factory=_default_data_dir)
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Self:
        """Build settings from the environment.

        ``MAX_DATA_DIR`` overrides the data directory; host and port stay at
        the loopback defaults from the architecture.
        """
        env = os.environ if environ is None else environ
        raw_data_dir = env.get("MAX_DATA_DIR")
        if raw_data_dir:
            return cls(data_dir=Path(raw_data_dir).expanduser())
        return cls()

    @property
    def database_path(self) -> Path:
        """Path of the single SQLite store file."""
        return self.data_dir / "maxd.sqlite3"

    @property
    def chrome_profile_dir(self) -> Path:
        """User data directory of Max's own Chrome profile."""
        return self.data_dir / "chrome-profile"
