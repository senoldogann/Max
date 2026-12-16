"""Settings precedence: environment, then the settings file, then the defaults."""

import io
import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest

from maxd import main as main_module
from maxd.json_logging import JsonFormatter
from maxd.main import report_settings
from maxd.model_choice import CLI_DEFAULT, ModelChoice
from maxd.settings import FILE_KEYS, Settings, masked, write_settings_file

FILE = "settings.json"
FULL: dict[str, object] = {
    "version": 1,
    "provider": "opencode-go",
    "opencode_go_model": "glm-file",
    "claude_model": "opus",
    "claude_effort": "high",
    "public_url": "https://max.example.test:8443",
    "tailnet_port": 9000,
    "apns_key_id": "KEY1234567",
    "apns_team_id": "TEAM123456",
    "apns_topic": "test.max.engine",
    "instant_commands": 0,
}


def _write(tmp_path: Path, data: Mapping[str, object]) -> Path:
    path = tmp_path / FILE
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _load(tmp_path: Path, env: Mapping[str, str] | None = None) -> Settings:
    return Settings.load({"MAX_DATA_DIR": str(tmp_path), **({} if env is None else env)})


def test_the_file_fills_every_setting_and_its_source(tmp_path: Path) -> None:
    _write(tmp_path, FULL)
    settings = _load(tmp_path)
    assert settings.provider == "opencode-go"
    assert settings.opencode_go_model == "glm-file"
    assert settings.claude_choice == ModelChoice("opus", "high")
    assert settings.public_url == "https://max.example.test:8443"
    assert settings.tailnet_port == 9000
    assert settings.apns_configured
    assert settings.instant_commands is False
    assert settings.sources == dict.fromkeys(FILE_KEYS, "file")
    assert settings.file_problems == ()


def test_the_environment_wins_key_by_key(tmp_path: Path) -> None:
    _write(tmp_path, FULL)
    settings = _load(
        tmp_path,
        {"MAX_PROVIDER": "claude-subscription", "MAX_TAILNET_PORT": "9010"},
    )
    assert settings.provider == "claude-subscription"
    assert settings.tailnet_port == 9010
    assert settings.opencode_go_model == "glm-file"
    assert settings.sources["provider"] == "env"
    assert settings.sources["tailnet_port"] == "env"
    assert settings.sources["apns_topic"] == "file"


def test_an_empty_environment_variable_counts_as_unset(tmp_path: Path) -> None:
    _write(tmp_path, FULL)
    settings = _load(tmp_path, {"MAX_PROVIDER": "  ", "MAX_APNS_TOPIC": ""})
    assert settings.provider == "opencode-go"
    assert settings.apns_topic == "test.max.engine"
    assert settings.sources["provider"] == "file"


def test_a_missing_file_means_defaults(tmp_path: Path) -> None:
    settings = _load(tmp_path)
    assert settings.provider == "claude-subscription"
    assert settings.public_url is None
    assert settings.sources == dict.fromkeys(FILE_KEYS, "default")
    assert settings.file_problems == ()


def test_a_broken_file_is_reported_and_ignored(tmp_path: Path) -> None:
    (tmp_path / FILE).write_text("{", encoding="utf-8")
    settings = _load(tmp_path)
    assert settings.provider == "claude-subscription"
    assert settings.sources == dict.fromkeys(FILE_KEYS, "default")
    assert [problem.setting for problem in settings.file_problems] == [None]
    assert "JSON" in settings.file_problems[0].reason


def test_invalid_utf8_is_reported_like_a_broken_file(tmp_path: Path) -> None:
    path = tmp_path / FILE
    raw = b'{"version": 1, "provider": "\xff"}'
    path.write_bytes(raw)
    settings = _load(tmp_path)
    assert settings.provider == "claude-subscription"
    assert settings.sources == dict.fromkeys(FILE_KEYS, "default")
    assert [problem.setting for problem in settings.file_problems] == [None]
    assert settings.file_problems[0].error_type == "UnicodeDecodeError"
    assert "UTF-8" in settings.file_problems[0].reason
    assert path.read_bytes() == raw


@pytest.mark.parametrize(
    "error",
    [
        PermissionError(13, "Permission denied"),
        OSError(5, "Input/output error"),
    ],
)
def test_an_unreadable_file_is_reported_and_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: OSError
) -> None:
    path = tmp_path / FILE
    raw = b'{"version": 1, "provider": "opencode-go"}'
    path.write_bytes(raw)
    original = Path.read_text

    def denied(self: Path, *args: object, **kwargs: object) -> str:
        if self == path:
            raise error
        return original(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", denied)
    settings = _load(tmp_path)
    assert settings.provider == "claude-subscription"
    assert settings.sources == dict.fromkeys(FILE_KEYS, "default")
    assert [problem.setting for problem in settings.file_problems] == [None]
    assert settings.file_problems[0].error_type == type(error).__name__
    assert "cannot be read" in settings.file_problems[0].reason
    assert path.read_bytes() == raw


def test_main_logs_an_unreadable_file_after_logging_starts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / FILE
    raw = b'{"version": 1, "provider": "secret-value-\xff"}'
    path.write_bytes(raw)
    started: list[Settings] = []
    monkeypatch.setattr(main_module, "_start", started.append)
    monkeypatch.setenv("MAX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MAX_LOG_DIR", str(tmp_path / "logs"))
    main_module.main()
    assert len(started) == 1
    assert path.read_bytes() == raw
    captured = capsys.readouterr()
    lines = [json.loads(line) for line in captured.out.splitlines() if line.startswith("{")]
    problems = [line for line in lines if line.get("message") == "settings_file_problem"]
    assert len(problems) == 1
    assert problems[0]["path"] == str(path)
    assert problems[0]["error_type"] == "UnicodeDecodeError"
    assert "secret-value" not in captured.out
    assert "secret-value" not in captured.err


def test_an_unknown_key_is_reported_and_ignored(tmp_path: Path) -> None:
    _write(tmp_path, {**FULL, "host": "0.0.0.0", "data_dir": "/tmp/elsewhere"})
    settings = _load(tmp_path)
    assert settings.data_dir == tmp_path
    assert settings.apns_topic == "test.max.engine"
    assert sorted(problem.setting or "" for problem in settings.file_problems) == [
        "data_dir",
        "host",
    ]


def test_a_newer_version_is_refused(tmp_path: Path) -> None:
    _write(tmp_path, {**FULL, "version": 2})
    settings = _load(tmp_path)
    assert settings.provider == "claude-subscription"
    assert [problem.setting for problem in settings.file_problems] == ["version"]


def test_the_file_refuses_scripted(tmp_path: Path) -> None:
    _write(tmp_path, {**FULL, "provider": "scripted"})
    settings = _load(tmp_path)
    assert settings.provider == "claude-subscription"
    assert settings.sources["provider"] == "default"
    assert settings.apns_topic == "test.max.engine"
    assert [problem.setting for problem in settings.file_problems] == ["provider"]
    assert "scripted" in settings.file_problems[0].reason


def test_scripted_stays_available_from_the_environment(tmp_path: Path) -> None:
    _write(tmp_path, FULL)
    settings = _load(
        tmp_path,
        {
            "MAX_PROVIDER": "scripted",
            "MAX_TEST_MODE": "1",
            "MAX_SCRIPTED_PROVIDER_FILE": str(tmp_path / "reply.json"),
        },
    )
    assert settings.provider == "scripted"
    assert settings.sources["provider"] == "env"
    assert settings.sources["apns_topic"] == "file"


def test_masked_shows_only_the_tail() -> None:
    assert masked("KEY1234567") == "***4567"
    assert masked("") == ""
    assert masked("abc") == "***"


def test_the_writer_is_atomic_and_private(tmp_path: Path) -> None:
    path = tmp_path / FILE
    write_settings_file(path, {"apns_topic": "prod.max.engine"})
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "version": 1,
        "apns_topic": "prod.max.engine",
    }
    assert path.stat().st_mode & 0o777 == 0o600
    assert [entry.name for entry in tmp_path.iterdir()] == [FILE]


def test_the_writer_keeps_the_old_file_on_failure(tmp_path: Path) -> None:
    path = _write(tmp_path, FULL)
    before = path.read_bytes()
    with pytest.raises(TypeError):
        write_settings_file(path, cast("dict[str, str | int]", {"apns_topic": object()}))
    assert path.read_bytes() == before
    assert [entry.name for entry in tmp_path.iterdir()] == [FILE]


def test_the_source_report_carries_no_value(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _write(tmp_path, FULL)
    settings = _load(tmp_path)
    with caplog.at_level(logging.INFO, logger="maxd.main"):
        report_settings(settings)
    assert caplog.records[0].__dict__["sources"] == dict.fromkeys(FILE_KEYS, "file")
    assert "KEY1234567" not in caplog.text
    assert "TEAM123456" not in caplog.text


def test_a_problem_keeps_its_setting_name_through_the_log_formatter(tmp_path: Path) -> None:
    """A field named ``key`` would be redacted, so the name must be ``setting``."""
    _write(tmp_path, {**FULL, "host": "0.0.0.0", "tailnet_port": "nine"})
    settings = _load(tmp_path)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("maxd.main")
    logger.addHandler(handler)
    level = logger.level
    logger.setLevel(logging.ERROR)
    try:
        report_settings(settings)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
    lines = [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]
    problems = [line for line in lines if line.get("message") == "settings_file_problem"]
    assert sorted(line["setting"] for line in problems) == ["host", "tailnet_port"]
    assert "[redacted]" not in stream.getvalue()
    assert "0.0.0.0" not in stream.getvalue()
    assert "nine" not in stream.getvalue()


def test_the_claude_model_and_effort_follow_the_same_precedence(tmp_path: Path) -> None:
    _write(tmp_path, FULL)
    settings = _load(tmp_path, {"MAX_CLAUDE_MODEL": "haiku", "MAX_CLAUDE_EFFORT": "low"})
    assert settings.claude_choice == ModelChoice("haiku", "low")
    assert settings.sources["claude_model"] == "env"
    assert settings.sources["claude_effort"] == "env"


def test_an_unset_claude_model_and_effort_leave_the_cli_alone(tmp_path: Path) -> None:
    settings = _load(tmp_path)
    assert settings.claude_choice == CLI_DEFAULT


@pytest.mark.parametrize(
    ("key", "value", "kept"),
    [
        ("claude_model", "opus; rm -rf /", ModelChoice("", "high")),
        ("claude_effort", "max", ModelChoice("opus", "default")),
        ("claude_effort", "HIGH", ModelChoice("opus", "default")),
    ],
)
def test_a_bad_claude_choice_is_reported_and_ignored(
    tmp_path: Path, key: str, value: str, kept: ModelChoice
) -> None:
    _write(tmp_path, {**FULL, key: value})
    settings = _load(tmp_path)
    # One bad value never discards the other one.
    assert settings.claude_choice == kept
    assert [problem.setting for problem in settings.file_problems] == [key]


def test_a_blank_claude_model_means_the_cli_default(tmp_path: Path) -> None:
    _write(tmp_path, {**FULL, "claude_model": "  "})
    settings = _load(tmp_path)
    assert settings.claude_choice == ModelChoice("", "high")
    assert settings.file_problems == ()
