"""Reading the system's IANA zone and locale for the context block."""

import sys

import pytest

from maxd.agent.local_time import (
    LocalTimeUnavailable,
    bcp47_locale,
    system_locale,
    system_zone,
    zone_from_link,
)


@pytest.mark.parametrize(
    ("target", "zone"),
    [
        ("/var/db/timezone/zoneinfo/Europe/Istanbul", "Europe/Istanbul"),
        ("/usr/share/zoneinfo/Europe/Berlin", "Europe/Berlin"),
        ("../usr/share/zoneinfo/America/Argentina/Buenos_Aires", "America/Argentina/Buenos_Aires"),
        ("/usr/share/zoneinfo/posix/Asia/Tokyo", "Asia/Tokyo"),
        ("/usr/share/zoneinfo/Etc/UTC", "Etc/UTC"),
        ("/usr/share/zoneinfo/Mars/Olympus", None),
        ("/usr/share/zoneinfo/", None),
        ("/etc/some-other-file", None),
    ],
)
def test_zone_from_link_reads_the_iana_name_after_zoneinfo(target: str, zone: str | None) -> None:
    assert zone_from_link(target) == zone


@pytest.mark.parametrize(
    ("value", "tag"),
    [
        ("tr_FI", "tr-FI"),
        ("en_US.UTF-8", "en-US"),
        ("en_US@rg=trzzzz", "en-US"),
        ("zh_Hans_CN", "zh-Hans-CN"),
        ("C.UTF-8", "C"),
        ("tr", "tr"),
    ],
)
def test_bcp47_locale(value: str, tag: str) -> None:
    assert bcp47_locale(value) == tag


def test_tz_names_the_system_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", ":Europe/Istanbul")
    assert system_zone() == "Europe/Istanbul"


def test_an_unknown_tz_is_an_error_not_a_guess(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "Mars/Olympus")
    with pytest.raises(LocalTimeUnavailable, match="Mars/Olympus"):
        _ = system_zone()


def test_without_tz_the_zone_comes_from_etc_localtime(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real system link: on a Mac or a CI runner it names an IANA zone."""
    monkeypatch.delenv("TZ", raising=False)
    assert zone_from_link(f"zoneinfo/{system_zone()}") is not None


@pytest.mark.skipif(sys.platform == "darwin", reason="the Mac reads NSLocale, not the variables")
def test_posix_locale_variables_most_specific_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.setenv("LC_MESSAGES", "tr_TR.UTF-8")
    monkeypatch.delenv("LC_ALL", raising=False)
    assert system_locale() == "tr-TR"
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)
    assert system_locale() == "C"


@pytest.mark.skipif(sys.platform != "darwin", reason="NSLocale exists only on macOS")
def test_the_mac_locale_ignores_the_terminal_lang(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANG", "C.UTF-8")
    locale = system_locale()
    assert locale != "C"
    assert "_" not in locale and "." not in locale
