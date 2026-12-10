"""Engine settings."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Self

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8770
DEFAULT_OPENCODE_GO_MODEL = "glm-5.3-flash"
DEFAULT_PROVIDER = "claude-subscription"
type ProviderName = Literal["claude-subscription", "opencode-go"]


def _provider_name(name: str) -> ProviderName:
    if name == "claude-subscription" or name == "opencode-go":
        return name
    raise ValueError("MAX_PROVIDER must be one of: claude-subscription, opencode-go")


def _default_data_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "Max"


def _default_log_dir() -> Path:
    return Path.home() / "Library" / "Logs" / "Max"


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings for maxd."""

    data_dir: Path = field(default_factory=_default_data_dir)
    log_dir: Path = field(default_factory=_default_log_dir)
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    provider: ProviderName = DEFAULT_PROVIDER
    opencode_go_model: str = DEFAULT_OPENCODE_GO_MODEL

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Self:
        """Build settings from the environment.

        ``MAX_DATA_DIR`` overrides the data directory and ``MAX_LOG_DIR``
        overrides the log directory; host and port stay at the loopback
        defaults from the architecture.
        """
        env = os.environ if environ is None else environ
        raw_data_dir = env.get("MAX_DATA_DIR")
        raw_log_dir = env.get("MAX_LOG_DIR")
        model = env.get("MAX_OPENCODE_GO_MODEL", "").strip() or DEFAULT_OPENCODE_GO_MODEL
        return cls(
            data_dir=Path(raw_data_dir).expanduser() if raw_data_dir else _default_data_dir(),
            log_dir=Path(raw_log_dir).expanduser() if raw_log_dir else _default_log_dir(),
            provider=_provider_name(env.get("MAX_PROVIDER", DEFAULT_PROVIDER).strip()),
            opencode_go_model=model,
        )

    @property
    def database_path(self) -> Path:
        """Path of the single SQLite store file."""
        return self.data_dir / "maxd.sqlite3"

    @property
    def chrome_profile_dir(self) -> Path:
        """User data directory of Max's own Chrome profile."""
        return self.data_dir / "chrome-profile"
