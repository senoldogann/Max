"""Settings defaults and environment override."""

from pathlib import Path

from maxd.settings import Settings


def test_defaults() -> None:
    settings = Settings.from_env({})
    assert settings.data_dir == (Path.home() / "Library" / "Application Support" / "Max")
    assert settings.log_dir == (Path.home() / "Library" / "Logs" / "Max")
    assert settings.host == "127.0.0.1"
    assert settings.port == 8770


def test_data_dir_env_override(tmp_path: Path) -> None:
    settings = Settings.from_env({"MAX_DATA_DIR": str(tmp_path)})
    assert settings.data_dir == tmp_path
    assert settings.database_path == tmp_path / "maxd.sqlite3"


def test_log_dir_env_override(tmp_path: Path) -> None:
    settings = Settings.from_env({"MAX_LOG_DIR": str(tmp_path)})
    assert settings.log_dir == tmp_path


def test_pairing_timeout_defaults() -> None:
    settings = Settings.from_env({})
    assert settings.pairing_code_seconds == 300.0
    assert settings.pairing_confirm_seconds == 120.0


def test_pairing_timeout_overrides_need_test_mode() -> None:
    env = {
        "MAX_TEST_MODE": "1",
        "MAX_PAIRING_CODE_SECONDS": "10",
        "MAX_PAIRING_CONFIRM_SECONDS": "5",
    }
    settings = Settings.from_env(env)
    assert settings.pairing_code_seconds == 10.0
    assert settings.pairing_confirm_seconds == 5.0


def test_pairing_timeout_overrides_rejected_without_test_mode() -> None:
    try:
        Settings.from_env({"MAX_PAIRING_CODE_SECONDS": "10"})
    except ValueError as error:
        assert str(error) == "MAX_PAIRING_CODE_SECONDS needs MAX_TEST_MODE=1"
    else:
        raise AssertionError("expected ValueError")
    try:
        Settings.from_env({"MAX_PAIRING_CONFIRM_SECONDS": "5"})
    except ValueError as error:
        assert str(error) == "MAX_PAIRING_CONFIRM_SECONDS needs MAX_TEST_MODE=1"
    else:
        raise AssertionError("expected ValueError")


def test_pairing_timeout_overrides_must_be_in_range() -> None:
    for env in (
        {"MAX_TEST_MODE": "1", "MAX_PAIRING_CODE_SECONDS": "0"},
        {"MAX_TEST_MODE": "1", "MAX_PAIRING_CODE_SECONDS": "601"},
        {"MAX_TEST_MODE": "1", "MAX_PAIRING_CONFIRM_SECONDS": "0"},
        {"MAX_TEST_MODE": "1", "MAX_PAIRING_CONFIRM_SECONDS": "601"},
    ):
        try:
            Settings.from_env(env)
        except ValueError:
            pass
        else:
            raise AssertionError(f"expected ValueError for {env}")


def test_port_override_needs_test_mode() -> None:
    assert Settings.from_env({"MAX_TEST_MODE": "1", "MAX_PORT": "18770"}).port == 18770
    try:
        Settings.from_env({"MAX_PORT": "18770"})
    except ValueError as error:
        assert str(error) == "MAX_PORT needs MAX_TEST_MODE=1"
    else:
        raise AssertionError("expected ValueError")


def test_port_override_that_is_not_a_number_names_the_variable() -> None:
    try:
        Settings.from_env({"MAX_TEST_MODE": "1", "MAX_PORT": "abc"})
    except ValueError as error:
        assert str(error) == "MAX_PORT must be an integer, got 'abc'"
    else:
        raise AssertionError("expected ValueError")


def test_port_override_takes_ascii_digits_only() -> None:
    # Python's int() takes underscores, signs and non-ASCII digits; Swift's
    # Int() takes only ASCII digits (and a sign). The app and maxd must agree,
    # so a value the app refuses never starts a stray maxd (task 382).
    for given in ("1_000", "\u0661\u0662\u0663", "\uff11\uff18\uff17\uff17\uff10", "+18770"):
        try:
            Settings.from_env({"MAX_TEST_MODE": "1", "MAX_PORT": given})
        except ValueError as error:
            assert str(error) == f"MAX_PORT must be an integer, got {given!r}"
        else:
            raise AssertionError(f"expected ValueError for {given!r}")
