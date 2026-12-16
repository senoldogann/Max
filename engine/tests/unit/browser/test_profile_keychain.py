"""The keychain marker, the sign-in window argv and the readable count.

Task 555: a profile is always read with the key it was written with, the
owner signs in in an ordinary window, and an import ends by counting the
cookies Max can read. Ported from Dot's ``browser/keychain.py``,
``browser/login.py`` and ``browser/readable.py``.
"""

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest

from maxd.browser.driver.launch import ignored_default_args
from maxd.browser.driver.types import BrowserConfig, BrowserDriverError
from maxd.browser.profile import (
    InvalidSignInURLError,
    KeychainMarkerError,
    count_context_cookies,
    keep_session_cookies,
    keychain_switches,
    marker_path,
    parse_marker,
    playwright_defaults_to_drop,
    read_keychain_mode,
    readable_cookie_count,
    sign_in_argv,
    validate_sign_in_url,
    with_crashed_exit,
    write_keychain_mode,
)
from maxd.browser.profile.preferences import PreferencesError
from maxd.browser.profile.readable import ContextLauncher


def test_missing_marker_infers_from_the_channel() -> None:
    # How Max launched before the marker existed: branded Chrome used the
    # system key, the bundled Chromium the mock one.
    assert parse_marker(None, "chrome") == "system"
    assert parse_marker(None, None) == "mock"


def test_marker_names_the_mode_whatever_the_channel() -> None:
    assert parse_marker("system\n", None) == "system"
    assert parse_marker(" mock ", "chrome") == "mock"


def test_unknown_marker_is_refused_not_guessed() -> None:
    with pytest.raises(KeychainMarkerError):
        parse_marker("keychain", "chrome")
    with pytest.raises(KeychainMarkerError):
        parse_marker("", "chrome")


def test_marker_round_trips_through_the_profile(tmp_path: Path) -> None:
    assert read_keychain_mode(tmp_path, "chrome") == "system"
    write_keychain_mode(tmp_path, "mock")
    assert marker_path(tmp_path).read_text(encoding="utf-8") == "mock\n"
    assert read_keychain_mode(tmp_path, "chrome") == "mock"
    write_keychain_mode(tmp_path, "system")
    assert read_keychain_mode(tmp_path, None) == "system"


def test_switches_per_mode() -> None:
    assert keychain_switches("system") == []
    assert keychain_switches("mock") == ["--use-mock-keychain", "--password-store=basic"]
    assert playwright_defaults_to_drop("system") == [
        "--use-mock-keychain",
        "--password-store=basic",
    ]
    assert playwright_defaults_to_drop("mock") == []


def test_launch_drops_follow_the_marker() -> None:
    # Defaults keep the pre-marker behaviour per channel.
    assert ignored_default_args("chrome") == [
        "--enable-automation",
        "--use-mock-keychain",
        "--password-store=basic",
    ]
    assert ignored_default_args(None) == ["--enable-automation"]
    # A marker wins over the channel, both ways.
    assert ignored_default_args("chrome", "mock") == ["--enable-automation"]
    assert ignored_default_args(None, "system") == [
        "--enable-automation",
        "--use-mock-keychain",
        "--password-store=basic",
    ]


def test_sign_in_argv_is_an_ordinary_window(tmp_path: Path) -> None:
    argv = sign_in_argv(tmp_path, "https://example.com/login", "system")
    assert argv[0].endswith("Google Chrome")
    assert f"--user-data-dir={tmp_path}" in argv
    assert "--no-first-run" in argv
    assert argv[-1] == "https://example.com/login"
    # Nothing that reports automation, and no mock keychain for system.
    assert not any("automation" in arg or "mock" in arg for arg in argv)
    assert not any(arg.startswith("--remote-debugging") for arg in argv)


def test_sign_in_argv_carries_the_mock_switches_for_a_mock_profile(tmp_path: Path) -> None:
    argv = sign_in_argv(tmp_path, None, "mock", binary=Path("/opt/chrome"))
    assert argv[0] == "/opt/chrome"
    assert "--use-mock-keychain" in argv
    assert "--password-store=basic" in argv


def test_sign_in_url_must_be_http() -> None:
    assert validate_sign_in_url(None) is None
    assert validate_sign_in_url("http://localhost:3000/login") == "http://localhost:3000/login"
    for bad in ("file:///etc/passwd", "chrome://settings", "example.com", "--incognito", ""):
        with pytest.raises(InvalidSignInURLError):
            validate_sign_in_url(bad)


class _FixtureContext:
    """A context whose cookies come from a fixture profile's Cookies DB."""

    def __init__(self, profile_dir: Path) -> None:
        self._profile_dir = profile_dir
        self.closed = False

    async def cookies(self) -> list[dict[str, object]]:
        connection = sqlite3.connect(self._profile_dir / "Default" / "Cookies")
        try:
            rows = connection.execute("select host_key, value from cookies").fetchall()
        finally:
            connection.close()
        return [{"name": host, "value": value} for host, value in rows]

    async def close(self) -> None:
        self.closed = True


class _FixturePlaywright:
    def __init__(self) -> None:
        self.stopped = False

    async def stop(self) -> None:
        self.stopped = True


def _fixture_profile(tmp_path: Path, cookie_count: int) -> Path:
    profile = tmp_path / "chrome-profile"
    (profile / "Default").mkdir(parents=True)
    connection = sqlite3.connect(profile / "Default" / "Cookies")
    connection.execute("create table cookies (host_key text, value text)")
    connection.executemany(
        "insert into cookies values (?, ?)",
        [(f"site-{index}.example", "secret-value") for index in range(cookie_count)],
    )
    connection.commit()
    connection.close()
    return profile


def test_readable_count_against_a_fixture_profile(tmp_path: Path) -> None:
    profile = _fixture_profile(tmp_path, 3)
    seen: list[BrowserConfig] = []
    context = _FixtureContext(profile)
    playwright = _FixturePlaywright()

    async def launcher(config: BrowserConfig) -> tuple[_FixturePlaywright, _FixtureContext]:
        seen.append(config)
        return playwright, context

    count = asyncio.run(readable_cookie_count(profile, launcher=launcher))

    assert count == 3
    assert seen[0].profile_dir == profile
    assert seen[0].channel == "chrome"
    assert seen[0].headless is True
    assert context.closed
    assert playwright.stopped


def test_count_context_cookies_counts_only(tmp_path: Path) -> None:
    profile = _fixture_profile(tmp_path, 0)
    assert asyncio.run(count_context_cookies(_FixtureContext(profile))) == 0


def test_a_timed_out_count_closes_the_chrome_it_launched(tmp_path: Path) -> None:
    """Task 715: the import's 120 s count limit could cancel the launch
    mid-flight; the headless Chrome it then finished starting stayed on
    Max's profile with nobody to close it, and later runs were refused
    ``max_profile_held``. The launch now runs to its end and is closed
    before the timeout is answered."""
    profile = _fixture_profile(tmp_path, 1)
    context = _FixtureContext(profile)
    playwright = _FixturePlaywright()
    release = asyncio.Event()

    async def hanging_launcher(
        config: BrowserConfig,
    ) -> tuple[_FixturePlaywright, _FixtureContext]:
        await release.wait()
        return playwright, context

    async def check() -> None:
        count = asyncio.create_task(_timed_out_count(profile, hanging_launcher))
        await asyncio.sleep(0.05)
        # The limit ran out, but the launch is still finishing: the
        # count cannot answer (and free the profile) yet.
        assert not count.done()
        assert not context.closed
        release.set()
        with pytest.raises(TimeoutError):
            await count
        assert context.closed
        assert playwright.stopped

    asyncio.run(check())


async def _timed_out_count(profile: Path, launcher: ContextLauncher) -> int:
    async with asyncio.timeout(0.01):
        return await readable_cookie_count(profile, launcher=launcher)


def test_launch_refusals_are_driver_errors() -> None:
    """Task 715: ``launch_context`` reads the keychain marker and the
    preferences before Chrome starts; as plain exceptions those refusals
    escaped the browser tools' ``BrowserDriverError`` handler and
    crashed the tool instead of answering the model."""
    assert issubclass(KeychainMarkerError, BrowserDriverError)
    assert issubclass(PreferencesError, BrowserDriverError)


def test_with_crashed_exit_keeps_other_preferences() -> None:
    kept = {"profile": {"name": "Default"}, "browser": {"check_default_browser": False}}
    assert with_crashed_exit(kept) == {
        "profile": {"name": "Default", "exit_type": "Crashed", "exited_cleanly": False},
        "browser": {"check_default_browser": False},
    }
    already = {"profile": {"exit_type": "Crashed", "exited_cleanly": False}}
    assert with_crashed_exit(already) is already


def test_keep_session_cookies_writes_only_when_asked_or_present(tmp_path: Path) -> None:
    # A fresh profile has nothing to keep; an import (create=True) does.
    keep_session_cookies(tmp_path, create=False)
    assert not (tmp_path / "Default" / "Preferences").exists()
    keep_session_cookies(tmp_path, create=True)
    written = json.loads((tmp_path / "Default" / "Preferences").read_text(encoding="utf-8"))
    assert written == {"profile": {"exit_type": "Crashed", "exited_cleanly": False}}
