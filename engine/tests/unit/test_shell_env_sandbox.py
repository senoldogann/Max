"""Unit tests for the shell environment filter and sandbox profile (task 321)."""

from pathlib import Path

from maxd.shell.env_filter import child_env, hides_secret, mask_secrets, secret_values
from maxd.shell.sandbox import sandbox_profile, sealed_paths

_HOME = Path("/Users/owner")
_DATA = Path("/Users/owner/Library/Application Support/Max")


def test_secret_looking_names_are_held_back() -> None:
    for name in (
        "GITHUB_TOKEN",
        "AWS_SECRET_ACCESS_KEY",
        "MY_API_KEY",
        "DB_PASSWORD",
        "SESSION_COOKIE",
        "GH_PAT",
        "SOME_DSN",
        "PRIVATE_SK",
        "DATABASE_URL",
    ):
        assert hides_secret(name, "value"), name


def test_ordinary_names_are_kept() -> None:
    for name in (
        "PATH",
        "HOME",
        "PWD",
        "OLDPWD",
        "SSH_AUTH_SOCK",
        "XDG_SESSION_TYPE",
        "GIT_AUTHOR_NAME",
        "HOMEBREW_NO_AUTO_UPDATE",
        "LANG",
    ):
        assert not hides_secret(name, "value"), name


def test_an_address_with_a_password_is_held_back_only_when_it_carries_one() -> None:
    assert hides_secret("HTTPS_PROXY", "http://user:pass@proxy.example:8080")
    assert not hides_secret("HTTPS_PROXY", "http://proxy.example:8080")
    assert not hides_secret("EDITOR_URL", "https://example.com")


def test_child_env_drops_max_and_secrets_and_sets_the_fixed_values() -> None:
    env = child_env(
        {
            "HOME": "/Users/owner",
            "PATH": "/usr/bin",
            "MAX_LOCAL_MCP_TOKEN": "token-value",
            "MAX_DATA_DIR": "/somewhere",
            "GITHUB_TOKEN": "ghp_value",
            "TERM": "xterm-256color",
        }
    )
    assert env == {
        "HOME": "/Users/owner",
        "PATH": "/usr/bin",
        "TERM": "dumb",
        "PAGER": "cat",
        "GIT_TERMINAL_PROMPT": "0",
    }


def test_secret_values_are_the_dropped_ones_worth_masking() -> None:
    login = {
        "MAX_LOCAL_MCP_TOKEN": "a-long-token-value",
        "GITHUB_TOKEN": "ghp_long_value",
        "SHORT_TOKEN": "abc",
        "HOME": "/Users/owner",
    }
    assert secret_values(login) == ("a-long-token-value", "ghp_long_value")
    assert (
        mask_secrets("token a-long-token-value and ghp_long_value", secret_values(login))
        == "token [secret hidden] and [secret hidden]"
    )


def test_profile_seals_the_data_dir_and_the_named_stores() -> None:
    profile = sandbox_profile(_HOME, _DATA, (_HOME / ".ssh/id_ed25519",), tainted=False)
    assert "(version 1)" in profile
    assert "(allow default)" in profile
    for sealed in sealed_paths(_HOME, _DATA):
        assert f'(subpath "{sealed}")' in profile, sealed
    assert f'(literal "{_HOME}/.ssh/id_ed25519")' in profile
    assert f'(literal "{_HOME}/.ssh/authorized_keys")' in profile
    # The agent socket is not named, so SSH keeps working.
    assert ".ssh/agent" not in profile
    assert "SSH_AUTH_SOCK" not in profile


def test_profile_denies_launch_services_pasteboard_jobs_and_security() -> None:
    profile = sandbox_profile(_HOME, _DATA, (), tainted=False)
    assert "(deny lsopen)" in profile
    assert "(deny job-creation)" in profile
    assert '(global-name "com.apple.pasteboard.1")' in profile
    assert '(global-name "com.apple.lsd.modifydb")' in profile
    assert '(global-name "com.apple.coreservices.launchservicesd")' in profile
    assert '(literal "/usr/bin/security")' in profile
    assert '(literal "/bin/launchctl")' in profile


def test_profile_denies_the_network_only_when_tainted() -> None:
    assert "(deny network*)" not in sandbox_profile(_HOME, _DATA, (), tainted=False)
    assert "(deny network*)" in sandbox_profile(_HOME, _DATA, (), tainted=True)


def test_profile_escapes_quotes_in_paths() -> None:
    odd = Path('/Users/own"er')
    profile = sandbox_profile(odd, odd / "Max", (), tainted=False)
    assert '\\"' in profile
