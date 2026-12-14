import asyncio
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import FastAPI

from maxd import main as main_module
from maxd.main import ClaudeConfig, OpenCodeGoConfig, ScriptedConfig, provider_config
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import Error, Provider
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.secrets import SecretReadError, Secrets
from maxd.settings import DEFAULT_OPENCODE_GO_MODEL, Settings


def test_default_provider_is_claude(tmp_path: Path) -> None:
    settings = Settings.from_env({"MAX_DATA_DIR": str(tmp_path)})
    assert settings.provider == "claude-subscription"
    assert provider_config(settings) == ClaudeConfig(tmp_path)


def test_go_selects_configured_model() -> None:
    settings = Settings.from_env(
        {"MAX_PROVIDER": "opencode-go", "MAX_OPENCODE_GO_MODEL": "test/model"}
    )
    assert provider_config(settings) == OpenCodeGoConfig("test/model")
    assert Settings.from_env({"MAX_PROVIDER": "opencode-go"}).opencode_go_model == (
        DEFAULT_OPENCODE_GO_MODEL
    )


def test_only_claude_subscription_selects_the_claude_tool_registry(tmp_path: Path) -> None:
    # tool_registry (and its schedule_create provider pin) is reached
    # only through _run_claude, which only ClaudeConfig selects.
    script = tmp_path / "script.json"
    script.write_text("[]", encoding="utf-8")
    cases = [
        ({"MAX_DATA_DIR": str(tmp_path)}, ClaudeConfig),
        ({"MAX_PROVIDER": "opencode-go"}, OpenCodeGoConfig),
        (
            {
                "MAX_PROVIDER": "scripted",
                "MAX_TEST_MODE": "1",
                "MAX_SCRIPTED_PROVIDER_FILE": str(script),
            },
            ScriptedConfig,
        ),
    ]
    for env, expected in cases:
        assert isinstance(provider_config(Settings.from_env(env)), expected)


def test_bad_provider_reports_allowed_values_without_echoing_input() -> None:
    with pytest.raises(ValueError, match=r"claude-subscription.*opencode-go") as error:
        Settings.from_env({"MAX_PROVIDER": "private-value-pasted-as-provider"})
    assert "private-value" not in str(error.value)


def _fake_security(tmp_path: Path, script: str) -> Path:
    executable = tmp_path / "fake-security"
    executable.write_text("#!/bin/sh\n" + script, encoding="utf-8")
    executable.chmod(0o700)
    return executable


def _get(executable: Path) -> str | None:
    return asyncio.run(Secrets({}, executable).get("opencode-go", "MAX_OPENCODE_GO_KEY"))


def test_keychain_item_not_found_is_missing(tmp_path: Path) -> None:
    assert _get(_fake_security(tmp_path, "exit 44\n")) is None


def test_keychain_other_exit_is_typed_and_does_not_expose_output(tmp_path: Path) -> None:
    executable = _fake_security(tmp_path, "printf 'do-not-echo'; printf 'private' >&2; exit 51\n")
    with pytest.raises(SecretReadError, match="exit code 51") as error:
        _get(executable)
    assert error.value.exit_code == 51
    assert "do-not-echo" not in str(error.value)
    assert "private" not in str(error.value)


def test_keychain_launch_and_decode_errors_report_only_the_type(tmp_path: Path) -> None:
    with pytest.raises(SecretReadError, match="FileNotFoundError") as launch:
        _get(tmp_path / "missing-security")
    assert launch.value.error_type == "FileNotFoundError"
    assert str(tmp_path) not in str(launch.value)
    with pytest.raises(SecretReadError, match="UnicodeDecodeError") as decode:
        _get(_fake_security(tmp_path, "printf '\\377'\n"))
    assert decode.value.error_type == "UnicodeDecodeError"


def test_open_code_selection_does_not_require_claude_cli(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    providers: list[Provider] = []

    def unexpected_claude_lookup() -> Path:
        raise AssertionError("OpenCode Go must not resolve the Claude executable")

    async def serve(_settings: Settings, app: FastAPI) -> None:
        providers.append(cast(Provider, app.state.provider))

    def no_logging(_level: int, _log_dir: Path) -> None:
        return None

    def fixed_computer_name() -> str:
        # scutil exists only on macOS; Linux CI has no ComputerName to read.
        return "Test Mac"

    monkeypatch.setattr(main_module, "_claude_executable", unexpected_claude_lookup)
    monkeypatch.setattr(main_module, "computer_name", fixed_computer_name)
    monkeypatch.setattr(main_module, "_serve", serve)
    monkeypatch.setattr(main_module, "configure_logging", no_logging)
    monkeypatch.setenv("MAX_PROVIDER", "opencode-go")
    monkeypatch.setenv("MAX_DATA_DIR", str(tmp_path))
    main_module.main()
    assert len(providers) == 1
    assert isinstance(providers[0], OpenCodeGo)


def test_provider_distinguishes_missing_key_from_keychain_error(tmp_path: Path) -> None:
    def unexpected_http_request(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("A Keychain failure must not make an HTTP request")

    async def event_from_fake_security(executable: Path) -> object:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(unexpected_http_request)
        ) as client:
            provider = OpenCodeGo(client, Secrets({}, executable), "test-model", ())
            return await anext(provider.stream([], "", None, CLI_DEFAULT))

    missing = asyncio.run(event_from_fake_security(_fake_security(tmp_path, "exit 44\n")))
    error = asyncio.run(event_from_fake_security(_fake_security(tmp_path, "exit 51\n")))
    assert missing == Error("auth", "OpenCode Go API key is not configured.")
    assert error == Error("unavailable", "Keychain read failed (exit code 51).")
