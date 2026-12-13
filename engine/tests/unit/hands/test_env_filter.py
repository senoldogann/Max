"""The environment a shell command gets (task 321, ported from Dot)."""

import pytest

from maxd.hands.env_filter import (
    FIXED_ENV,
    child_env,
    held_back_values,
    hides_secret,
    mask_secrets,
)


@pytest.mark.parametrize(
    "name",
    [
        "GITHUB_TOKEN",
        "OPENAI_API_KEY",
        "AWS_SECRET_ACCESS_KEY",
        "DB_PASSWORD",
        "SENTRY_DSN",
        "GH_PAT",
        "MY_PASS",
        "SLACK_WEBHOOK",
        "STRIPE_SK",
        "AUTH_HEADER",
        "SESSION",
        "KEYCHAIN_PASS",
        "XDG_SESSION_KEY",
        "github_token",
        "DATABASE_URL",
    ],
)
def test_secret_names_are_hidden(name: str) -> None:
    assert hides_secret(name, "x")


@pytest.mark.parametrize(
    "name",
    [
        "PATH",
        "HOME",
        "SSH_AUTH_SOCK",
        "TERM_SESSION_ID",
        "XDG_SESSION_TYPE",
        "PWD",
        "OLDPWD",
        "LANG",
        "GIT_AUTHOR_NAME",
        "HOMEBREW_NO_ANALYTICS",
        "KEYCHAIN_PATH",
    ],
)
def test_ordinary_names_are_kept(name: str) -> None:
    assert not hides_secret(name, "x")


def test_an_address_with_a_password_is_hidden() -> None:
    assert hides_secret("HTTPS_PROXY", "http://user:pw@proxy:8080")
    assert not hides_secret("HTTPS_PROXY", "http://proxy:8080")
    assert hides_secret("SERVICE_URL", "https://me:secret@api.example.com")


def test_child_env_drops_max_and_secrets_and_sets_fixed_values() -> None:
    login = {
        "PATH": "/usr/bin",
        "HOME": "/Users/o",
        "MAX_LOCAL_MCP_TOKEN": "tok",
        "max_data_dir": "/x",
        "GITHUB_TOKEN": "ghp",
        "TERM": "xterm-256color",
        "PAGER": "less",
    }
    env = child_env(login)
    assert env["PATH"] == "/usr/bin"
    assert env["HOME"] == "/Users/o"
    for gone in ("MAX_LOCAL_MCP_TOKEN", "max_data_dir", "GITHUB_TOKEN"):
        assert gone not in env
    assert env["TERM"] == "dumb"
    assert env["PAGER"] == "cat"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert {name: env[name] for name in FIXED_ENV} == dict(FIXED_ENV)


def test_held_back_values_are_masked_in_output() -> None:
    secrets = held_back_values(
        ({"GITHUB_TOKEN": "ghp_abcdefgh123", "PATH": "/usr/bin/long/path"}, {"MAX_X": "short"})
    )
    assert secrets == frozenset({"ghp_abcdefgh123"})
    assert mask_secrets("token=ghp_abcdefgh123 path=/usr/bin", secrets) == (
        "token=[redacted] path=/usr/bin"
    )
