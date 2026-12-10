"""The APNs settings decide whether pushes are on at all."""

import pytest

from maxd.settings import Settings

_APNS = {
    "MAX_APNS_KEY_ID": "KEY1234567",
    "MAX_APNS_TEAM_ID": "TEAM123456",
    "MAX_APNS_TOPIC": "com.max.app",
}


def test_pushes_are_off_without_the_three_settings() -> None:
    settings = Settings.from_env({})
    assert not settings.apns_configured
    assert settings.apns_environment == "sandbox"


def test_pushes_are_on_only_with_the_key_id_team_id_and_topic() -> None:
    assert Settings.from_env(_APNS).apns_configured
    for missing in _APNS:
        partial = {key: value for key, value in _APNS.items() if key != missing}
        assert not Settings.from_env(partial).apns_configured


def test_the_environment_selects_sandbox_or_production() -> None:
    settings = Settings.from_env({**_APNS, "MAX_APNS_ENVIRONMENT": "production"})
    assert settings.apns_environment == "production"
    with pytest.raises(ValueError, match="MAX_APNS_ENVIRONMENT"):
        Settings.from_env({**_APNS, "MAX_APNS_ENVIRONMENT": "staging"})
