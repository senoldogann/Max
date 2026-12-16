"""Engine settings: ``MAX_*`` env, then ``<data_dir>/settings.json``, then defaults.

The file exists because launchd starts maxd with a minimal environment, so
``MAX_APNS_*``, ``MAX_PUBLIC_URL`` and ``MAX_PROVIDER`` never reach it in
production. Only maxd writes the file, and secrets stay in the Keychain.
"""

import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Self, cast

from maxd.model_choice import DEFAULT_EFFORT, Effort, ModelChoice, valid_effort, valid_model

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8770
DEFAULT_TAILNET_PORT = 8771
DEFAULT_OPENCODE_GO_MODEL = "glm-5.3-flash"
DEFAULT_PROVIDER = "claude-subscription"
SETTINGS_FILE_NAME = "settings.json"
SETTINGS_FILE_VERSION = 1
MASKED_PREFIX = "***"
MASKED_TAIL = 4
DEFAULT_PAIRING_CODE_SECONDS = 300.0
DEFAULT_PAIRING_CONFIRM_SECONDS = 120.0
type ProviderName = Literal["claude-subscription", "opencode-go", "scripted"]
#: Reflection ships in shadow (task 544): accepted ops are recorded as
#: proposed rows and MEMORY.md is not written, until the replay gate
#: passes and the mode flips to ``on``.
type ReflectionMode = Literal["shadow", "on"]
type PushEnvironment = Literal["sandbox", "production"]
type Source = Literal["env", "file", "default"]

SOURCE_ENV: Source = "env"
SOURCE_FILE: Source = "file"
SOURCE_DEFAULT: Source = "default"


@dataclass(frozen=True, slots=True)
class SettingSpec:
    """One setting that comes from the environment or the settings file."""

    key: str
    env: str
    #: Masked in ``GET /v1/settings``: an identifier the client never edits in place.
    masked: bool


SETTINGS: tuple[SettingSpec, ...] = (
    SettingSpec("provider", "MAX_PROVIDER", False),
    SettingSpec("opencode_go_model", "MAX_OPENCODE_GO_MODEL", False),
    SettingSpec("claude_model", "MAX_CLAUDE_MODEL", False),
    SettingSpec("claude_effort", "MAX_CLAUDE_EFFORT", False),
    SettingSpec("public_url", "MAX_PUBLIC_URL", False),
    SettingSpec("tailnet_port", "MAX_TAILNET_PORT", False),
    SettingSpec("apns_key_id", "MAX_APNS_KEY_ID", True),
    SettingSpec("apns_team_id", "MAX_APNS_TEAM_ID", True),
    SettingSpec("apns_topic", "MAX_APNS_TOPIC", False),
    # 1/0, not a bool: settings values are str|int on the wire and in
    # the file (task 691); the app switch is a later kit task.
    SettingSpec("instant_commands", "MAX_INSTANT_COMMANDS", False),
)
SPECS: dict[str, SettingSpec] = {spec.key: spec for spec in SETTINGS}
FILE_KEYS: tuple[str, ...] = tuple(spec.key for spec in SETTINGS)
DEFAULTS: dict[str, str | int] = {
    "provider": DEFAULT_PROVIDER,
    "opencode_go_model": DEFAULT_OPENCODE_GO_MODEL,
    "claude_model": "",
    "claude_effort": DEFAULT_EFFORT,
    "public_url": "",
    "tailnet_port": DEFAULT_TAILNET_PORT,
    "apns_key_id": "",
    "apns_team_id": "",
    "apns_topic": "",
    "instant_commands": 1,
}


@dataclass(frozen=True, slots=True)
class SettingsProblem:
    """One reason a settings file or a ``PUT`` body did not pass validation."""

    path: Path
    #: The setting name; ``key`` would be redacted by the log formatter.
    setting: str | None
    reason: str
    #: The class of the read/parse error, for logs; never any file content.
    error_type: str | None = None


@dataclass(frozen=True, slots=True)
class FileSettings:
    """The values a settings file holds, and what was wrong with it."""

    values: Mapping[str, str | int]
    problems: tuple[SettingsProblem, ...]


class BadValue(ValueError):
    """A settings value violates the schema; the message says why."""


def _default_data_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "Max"


def _default_log_dir() -> Path:
    return Path.home() / "Library" / "Logs" / "Max"


def _data_dir(env: Mapping[str, str]) -> Path:
    raw = env.get("MAX_DATA_DIR", "").strip()
    return Path(raw).expanduser() if raw else _default_data_dir()


def _log_dir(env: Mapping[str, str]) -> Path:
    raw = env.get("MAX_LOG_DIR", "").strip()
    return Path(raw).expanduser() if raw else _default_log_dir()


def _provider_name(name: str, test_mode: bool) -> ProviderName:
    if name == "claude-subscription" or name == "opencode-go":
        return name
    if name == "scripted" and test_mode:
        return name
    raise ValueError(
        "MAX_PROVIDER must be one of: claude-subscription, opencode-go"
        " (scripted also needs MAX_TEST_MODE=1)"
    )


def masked(value: str) -> str:
    """Show only the last four characters of a value ``GET`` must not publish."""
    if not value:
        return ""
    if len(value) <= MASKED_TAIL:
        return MASKED_PREFIX
    return f"{MASKED_PREFIX}{value[-MASKED_TAIL:]}"


def _default_sources() -> dict[str, Source]:
    return {key: SOURCE_DEFAULT for key in FILE_KEYS}


def _port(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise BadValue("must be a whole number")
    if not 1 <= value <= 65535 or value in {443, 10000, DEFAULT_PORT}:
        raise BadValue(f"must be a port other than 443, 10000 and {DEFAULT_PORT}")
    return value


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise BadValue("must be a string")
    if MASKED_PREFIX in value:
        raise BadValue("a masked value cannot be saved; send the full value")
    return value.strip()


def _model(value: object) -> str:
    text = _text(value)
    if not valid_model(text):
        raise BadValue(
            "must be a model name or alias such as sonnet, opus or haiku,"
            " or empty for the CLI's own default"
        )
    return text


def _effort(value: object) -> Effort:
    text = _text(value)
    if not valid_effort(text):
        raise BadValue("must be one of: default, low, medium, high")
    return cast(Effort, text)


def check_value(key: str, value: object) -> str | int:
    """Return the normalized value of one setting, or raise ``BadValue``.

    ``provider`` takes only the real providers: ``scripted`` needs
    ``MAX_TEST_MODE=1`` and therefore stays in the environment.
    """
    if key == "provider":
        if value not in ("claude-subscription", "opencode-go"):
            raise BadValue(
                "must be claude-subscription or opencode-go; scripted stays in the environment"
            )
        return cast(str, value)
    if key == "instant_commands":
        if isinstance(value, bool) or value not in (0, 1, "0", "1"):
            raise BadValue("must be 1 (on) or 0 (off)")
        return int(value)
    if key == "tailnet_port":
        return _port(value)
    if key == "claude_model":
        return _model(value)
    if key == "claude_effort":
        return _effort(value)
    return _text(value)


def _parse_object(path: Path, data: Mapping[str, object]) -> FileSettings:
    if data.get("version") != SETTINGS_FILE_VERSION:
        return FileSettings(
            {}, (SettingsProblem(path, "version", f"must be {SETTINGS_FILE_VERSION}"),)
        )
    values: dict[str, str | int] = {}
    problems: list[SettingsProblem] = []
    for key in data:
        if key != "version" and key not in SPECS:
            problems.append(SettingsProblem(path, key, "is not a setting"))
    for spec in SETTINGS:
        if spec.key not in data:
            continue
        try:
            values[spec.key] = check_value(spec.key, data[spec.key])
        except BadValue as error:
            problems.append(SettingsProblem(path, spec.key, str(error)))
    return FileSettings(values, tuple(problems))


def read_settings_file(path: Path) -> FileSettings:
    """Read the file without raising; an unreadable or broken file reports why."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return FileSettings({}, ())
    except UnicodeDecodeError as error:
        return FileSettings(
            {},
            (SettingsProblem(path, None, f"is not valid UTF-8: {error}", type(error).__name__),),
        )
    except OSError as error:
        return FileSettings(
            {},
            (SettingsProblem(path, None, f"cannot be read: {error}", type(error).__name__),),
        )
    try:
        data: object = json.loads(raw)
    except json.JSONDecodeError as error:
        return FileSettings(
            {},
            (SettingsProblem(path, None, f"is not valid JSON: {error}", type(error).__name__),),
        )
    if not isinstance(data, dict):
        return FileSettings(
            {}, (SettingsProblem(path, None, "must hold a JSON object", "NotJSONObject"),)
        )
    return _parse_object(path, cast(dict[str, object], data))


def write_settings_file(path: Path, values: Mapping[str, str | int]) -> None:
    """Write the file atomically: a temp file beside it, fsync, rename, mode 0600.

    A failure leaves the previous file in place, so a rejected or interrupted
    save can never leave maxd without its settings.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp = tempfile.mkstemp(dir=path.parent, prefix=".settings-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            payload = {"version": SETTINGS_FILE_VERSION, **values}
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _reflection_mode(env: Mapping[str, str]) -> ReflectionMode:
    """``MAX_MEMORY_REFLECTION_MODE``: only an exact ``on`` writes memory.

    Engine-only, outside ``SETTINGS``, so it adds no field to
    ``GET /v1/settings`` while the shared API stays at version 3. Any
    other value, a typo included, stays ``shadow``: a background pass
    must never start writing memory because its mode was misspelled,
    and must never stop the engine from starting either.
    """
    return "on" if env.get("MAX_MEMORY_REFLECTION_MODE", "").strip() == "on" else "shadow"


def _test_port(env: Mapping[str, str], test_mode: bool) -> int:
    """``MAX_PORT``, test mode only: the UI tests run their maxd beside a real one."""
    given = env.get("MAX_PORT", "").strip()
    if not given:
        return DEFAULT_PORT
    if not test_mode:
        raise ValueError("MAX_PORT needs MAX_TEST_MODE=1")
    # ASCII digits only, like the app's Int(): Python's int() also takes
    # underscores, signs and non-ASCII digits, and the app must never stop
    # where maxd starts (task 382).
    if not (given.isascii() and given.isdigit()):
        raise ValueError(f"MAX_PORT must be an integer, got {given!r}")
    port = int(given)
    if not 1 <= port <= 65535:
        raise ValueError(f"MAX_PORT must be in [1, 65535], got {port}")
    return port


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings for maxd, with the source of each one."""

    data_dir: Path = field(default_factory=_default_data_dir)
    log_dir: Path = field(default_factory=_default_log_dir)
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    provider: ProviderName = DEFAULT_PROVIDER
    opencode_go_model: str = DEFAULT_OPENCODE_GO_MODEL
    #: The Claude Code model and effort every run uses: an empty model and the
    #: ``default`` effort leave the CLI's own choice alone.
    claude_model: str = ""
    claude_effort: Effort = DEFAULT_EFFORT
    tailnet_port: int = DEFAULT_TAILNET_PORT
    public_url: str | None = None
    apns_key_id: str = ""
    apns_team_id: str = ""
    apns_topic: str = ""
    #: Instant commands without a model turn (task 691), on by default.
    instant_commands: bool = True
    memory_reflection_mode: ReflectionMode = "shadow"
    test_mode: bool = False
    scripted_provider_file: Path | None = None
    approval_timeout_seconds: float = 600.0
    #: Where each conversation setting came from: ``env``, ``file`` or ``default``.
    sources: Mapping[str, Source] = field(default_factory=_default_sources)
    #: What was wrong with the settings file when this instance was built.
    file_problems: tuple[SettingsProblem, ...] = ()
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
    def load(cls, environ: Mapping[str, str]) -> Self:
        """Build settings from ``MAX_*``, then the settings file, then the defaults.

        An empty environment variable or an empty file value counts as unset.
        A missing file means defaults. A file that cannot be read, parsed or
        validated is reported in ``file_problems`` and ignored, so the engine
        still starts with the values it can trust.
        """
        found = read_settings_file(_data_dir(environ) / SETTINGS_FILE_NAME)
        return cls._build(environ, found.values, found.problems)

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Self:
        """Build settings from ``MAX_*`` only, ignoring any settings file."""
        return cls._build(environ, {}, ())

    @classmethod
    def _build(
        cls,
        env: Mapping[str, str],
        file_values: Mapping[str, str | int],
        problems: tuple[SettingsProblem, ...],
    ) -> Self:
        test_mode = env.get("MAX_TEST_MODE", "").strip() == "1"
        scripted = env.get("MAX_SCRIPTED_PROVIDER_FILE", "").strip()
        sources: dict[str, Source] = {}

        def pick(key: str) -> str | int:
            given = env.get(SPECS[key].env, "").strip()
            if given:
                sources[key] = SOURCE_ENV
                return given
            if key in file_values:
                sources[key] = SOURCE_FILE
                return file_values[key]
            sources[key] = SOURCE_DEFAULT
            return DEFAULTS[key]

        return cls(
            data_dir=_data_dir(env),
            log_dir=_log_dir(env),
            port=_test_port(env, test_mode),
            provider=_provider_name(str(pick("provider")), test_mode),
            opencode_go_model=str(pick("opencode_go_model")) or DEFAULT_OPENCODE_GO_MODEL,
            claude_model=_model(pick("claude_model")),
            claude_effort=_effort(pick("claude_effort")),
            tailnet_port=int(pick("tailnet_port")),
            public_url=str(pick("public_url")) or None,
            apns_key_id=str(pick("apns_key_id")),
            apns_team_id=str(pick("apns_team_id")),
            apns_topic=str(pick("apns_topic")),
            instant_commands=bool(check_value("instant_commands", pick("instant_commands"))),
            memory_reflection_mode=_reflection_mode(env),
            test_mode=test_mode,
            scripted_provider_file=Path(scripted).expanduser() if scripted else None,
            approval_timeout_seconds=float(env.get("MAX_APPROVAL_TIMEOUT_SECONDS", "600")),
            sources=sources,
            file_problems=problems,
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
    def claude_choice(self) -> ModelChoice:
        """The model and effort a run uses unless its schedule overrides them."""
        return ModelChoice(self.claude_model, self.claude_effort)

    @property
    def settings_path(self) -> Path:
        """Path of the file that holds the settings only maxd writes."""
        return self.data_dir / SETTINGS_FILE_NAME

    @property
    def database_path(self) -> Path:
        """Path of the single SQLite store file."""
        return self.data_dir / "maxd.sqlite3"

    @property
    def attachments_dir(self) -> Path:
        """Stored composer attachments, one file per id (docs/composer-attachments.md)."""
        return self.data_dir / "attachments"

    @property
    def media_dir(self) -> Path:
        """Fetched card pictures, one random-named file per row (docs/rich-replies.md)."""
        return self.data_dir / "artifacts" / "media"

    @property
    def runs_dir(self) -> Path:
        """Each run's own files, such as its browser downloads and screenshots."""
        return self.data_dir / "runs"

    @property
    def workspace_dir(self) -> Path:
        """The Max workspace: pages ``present_page`` may show stand here."""
        return self.data_dir / "workspace"

    @property
    def chrome_profile_dir(self) -> Path:
        """User data directory of Max's own Chrome profile."""
        return self.data_dir / "chrome-profile"
