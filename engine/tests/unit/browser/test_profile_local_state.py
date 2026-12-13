"""Local State parsing, profile layout and production browser config."""

import json
from pathlib import Path

from maxd.browser.driver import BrowserConfig
from maxd.browser.profile import (
    SourceProfile,
    cookie_files_to_copy,
    list_source_profiles,
    max_profile_layout,
    minimal_local_state,
    parse_local_state,
)
from maxd.settings import Settings

ONE_PROFILE = json.dumps(
    {
        "profile": {
            "info_cache": {"Default": {"name": "Person 1", "user_name": "owner@example.com"}},
            "last_used": "Default",
        }
    }
)

SEVERAL_PROFILES = json.dumps(
    {
        "profile": {
            "info_cache": {
                "Default": {"name": "Person 1", "user_name": "owner@example.com"},
                "Profile 1": {"name": "Work", "user_name": "owner@work.example"},
                "Profile 2": {"name": "Guest"},
            },
            "last_used": "Profile 1",
        }
    }
)


def test_parse_one_profile() -> None:
    assert parse_local_state(ONE_PROFILE) == (
        SourceProfile(
            directory_name="Default",
            display_name="Person 1",
            email="owner@example.com",
        ),
    )


def test_parse_several_profiles() -> None:
    assert parse_local_state(SEVERAL_PROFILES) == (
        SourceProfile("Default", "Person 1", "owner@example.com"),
        SourceProfile("Profile 1", "Work", "owner@work.example"),
        SourceProfile("Profile 2", "Guest", None),
    )


def test_parse_missing_fields_fall_back() -> None:
    content = json.dumps(
        {"profile": {"info_cache": {"Profile 3": {"user_name": ""}, "Profile 4": {}}}}
    )
    assert parse_local_state(content) == (
        SourceProfile("Profile 3", "Profile 3", None),
        SourceProfile("Profile 4", "Profile 4", None),
    )


def test_parse_without_info_cache_is_empty() -> None:
    assert parse_local_state("{}") == ()
    assert parse_local_state(json.dumps({"profile": {}})) == ()


def test_list_source_profiles_missing_file(tmp_path: Path) -> None:
    assert list_source_profiles(tmp_path) == ()


def test_list_source_profiles_reads_local_state(tmp_path: Path) -> None:
    (tmp_path / "Local State").write_text(SEVERAL_PROFILES, encoding="utf-8")
    profiles = list_source_profiles(tmp_path)
    assert [profile.directory_name for profile in profiles] == [
        "Default",
        "Profile 1",
        "Profile 2",
    ]


def test_cookie_files_to_copy_chooses_only_cookies() -> None:
    available = {"Cookies", "Cookies-journal", "Login Data", "History", "Extensions"}
    assert cookie_files_to_copy(available) == ("Cookies", "Cookies-journal")
    assert cookie_files_to_copy({"Cookies", "History"}) == ("Cookies",)
    assert cookie_files_to_copy({"History"}) == ()


def test_max_profile_layout(tmp_path: Path) -> None:
    layout = max_profile_layout(tmp_path)
    assert layout.user_data_dir == tmp_path / "chrome-profile"
    assert layout.profile_dir == tmp_path / "chrome-profile" / "Default"
    assert layout.local_state_path == tmp_path / "chrome-profile" / "Local State"


def test_minimal_local_state_names_default_profile() -> None:
    assert parse_local_state(minimal_local_state()) == (SourceProfile("Default", "Default", None),)


def test_browser_config_from_settings(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    config = BrowserConfig.from_settings(settings)
    assert settings.chrome_profile_dir == tmp_path / "chrome-profile"
    assert config.profile_dir == settings.chrome_profile_dir
    assert config.channel == "chrome"
    assert config.headless is False


def test_browser_config_is_headless_in_test_mode(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, test_mode=True)
    assert BrowserConfig.from_settings(settings).headless is True
