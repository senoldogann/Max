"""Engine settings."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Self

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8770
DEFAULT_TAILNET_PORT = 8771
DEFAULT_OPENCODE_GO_MODEL = "glm-5.3-flash"
DEFAULT_PROVIDER = "claude-subscription"
DEFAULT_PAIRING_CODE_SECONDS = 300.0
DEFAULT_PAIRING_CONFIRM_SECONDS = 120.0
type ProviderName = Literal["claude-subscription", "opencode-go", "scripted"]
type PushEnvironment = Literal["sandbox", "production"]


def _provider_name(name: str, test_mode: bool) -> ProviderName:
    if name == "claude-subscription" or name == "opencode-go":
        return name
    if name == "scripted" and test_mode:
        return name
    raise ValueError(
        "MAX_PROVIDER must be one of: claude-subscription, opencode-go"
        " (scripted also needs MAX_TEST_MODE=1)"
    )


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
    tailnet_port: int = DEFAULT_TAILNET_PORT
    public_url: str | None = None
    apns_key_id: str = ""
    apns_team_id: str = ""
    apns_topic: str = ""
    test_mode: bool = False
    scripted_provider_file: Path | None = None
    approval_timeout_seconds: float = 600.0
    pairing_code_seconds: float = DEFAULT_PAIRING_CODE_SECONDS
    pairing_confirm_seconds: float = DEFAULT_PAIRING_CONFIRM_SECONDS

    def __post_init__(self) -> None:
        if not 1 <= self.tailnet_port <= 65535 or self.tailnet_port in {443, 10000, self.port}:
            raise ValueError("MAX_TAILNET_PORT must use its own port, not 443 or 10000.")
        if self.provider == "scripted" and not self.test_mode:
            raise ValueError("MAX_PROVIDER=scripted also needs MAX_TEST_MODE=1")
        if self.provider == "scripted" and self.scripted_provider_file is None:
            raise ValueError("MAX_PROVIDER=scripted also needs MAX_SCRIPTED_PROVIDER_FILE")
        if not self.test_mode and self.approval_timeout_seconds != 600.0:
            raise ValueError("MAX_APPROVAL_TIMEOUT_SECONDS needs MAX_TEST_MODE=1")
        if not 0 < self.approval_timeout_seconds <= 600.0:
            raise ValueError("MAX_APPROVAL_TIMEOUT_SECONDS must be in (0, 600]")
        if not self.test_mode and self.pairing_code_seconds != DEFAULT_PAIRING_CODE_SECONDS:
            raise ValueError("MAX_PAIRING_CODE_SECONDS needs MAX_TEST_MODE=1")
        if not 0 < self.pairing_code_seconds <= 600.0:
            raise ValueError("MAX_PAIRING_CODE_SECONDS must be in (0, 600]")
        if not self.test_mode and self.pairing_confirm_seconds != DEFAULT_PAIRING_CONFIRM_SECONDS:
            raise ValueError("MAX_PAIRING_CONFIRM_SECONDS needs MAX_TEST_MODE=1")
        if not 0 < self.pairing_confirm_seconds <= 600.0:
            raise ValueError("MAX_PAIRING_CONFIRM_SECONDS must be in (0, 600]")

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
        test_mode = env.get("MAX_TEST_MODE", "").strip() == "1"
        script_file = env.get("MAX_SCRIPTED_PROVIDER_FILE", "").strip()
        return cls(
            data_dir=Path(raw_data_dir).expanduser() if raw_data_dir else _default_data_dir(),
            log_dir=Path(raw_log_dir).expanduser() if raw_log_dir else _default_log_dir(),
            provider=_provider_name(env.get("MAX_PROVIDER", DEFAULT_PROVIDER).strip(), test_mode),
            opencode_go_model=model,
            tailnet_port=int(env.get("MAX_TAILNET_PORT", str(DEFAULT_TAILNET_PORT))),
            public_url=env.get("MAX_PUBLIC_URL", "").strip() or None,
            apns_key_id=env.get("MAX_APNS_KEY_ID", "").strip(),
            apns_team_id=env.get("MAX_APNS_TEAM_ID", "").strip(),
            apns_topic=env.get("MAX_APNS_TOPIC", "").strip(),
            test_mode=test_mode,
            scripted_provider_file=Path(script_file).expanduser() if script_file else None,
            approval_timeout_seconds=float(env.get("MAX_APPROVAL_TIMEOUT_SECONDS", "600")),
            pairing_code_seconds=float(
                env.get("MAX_PAIRING_CODE_SECONDS", str(DEFAULT_PAIRING_CODE_SECONDS))
            ),
            pairing_confirm_seconds=float(
                env.get("MAX_PAIRING_CONFIRM_SECONDS", str(DEFAULT_PAIRING_CONFIRM_SECONDS))
            ),
        )

    @property
    def apns_configured(self) -> bool:
        """True when the key id, the team id and the topic are all set."""
        return bool(self.apns_key_id and self.apns_team_id and self.apns_topic)

    @property
    def database_path(self) -> Path:
        """Path of the single SQLite store file."""
        return self.data_dir / "maxd.sqlite3"

    @property
    def chrome_profile_dir(self) -> Path:
        """User data directory of Max's own Chrome profile."""
        return self.data_dir / "chrome-profile"
