"""Cookie import on temp directories that simulate a Chrome profile."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from maxd.browser.profile import (
    ChromeRunningError,
    CookiesNotFoundError,
    import_cookies,
    parse_local_state,
)


def make_source(tmp_path: Path) -> Path:
    """A fake Chrome user data dir with a Default profile and decoy files."""
    source = tmp_path / "chrome"
    profile = source / "Default"
    profile.mkdir(parents=True)
    connection = sqlite3.connect(profile / "Cookies")
    connection.execute("create table cookies (host_key text, value text)")
    connection.execute("insert into cookies values ('example.com', 'secret')")
    connection.commit()
    connection.close()
    (profile / "Cookies-journal").write_bytes(b"journal-bytes")
    (profile / "Login Data").write_bytes(b"passwords")
    (profile / "History").write_bytes(b"history")
    return source


def dead_pid() -> int:
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def test_import_copies_only_cookie_files(tmp_path: Path) -> None:
    source = make_source(tmp_path)
    max_dir = tmp_path / "max" / "chrome-profile"

    report = import_cookies(source, "Default", max_dir)

    destination = max_dir / "Default"
    assert report.source_profile == "Default"
    assert report.destination_profile_dir == destination
    assert [copied.name for copied in report.copied] == ["Cookies", "Cookies-journal"]
    assert report.copied[0].byte_size == (source / "Default" / "Cookies").stat().st_size
    assert report.copied[1].byte_size == len(b"journal-bytes")
    assert (destination / "Cookies").read_bytes() == (source / "Default" / "Cookies").read_bytes()
    assert (destination / "Cookies-journal").read_bytes() == b"journal-bytes"
    assert not (destination / "Login Data").exists()
    assert not (destination / "History").exists()
    assert report.local_state_written is True
    local_state = (max_dir / "Local State").read_text(encoding="utf-8")
    assert parse_local_state(local_state)[0].directory_name == "Default"


def test_import_refuses_while_chrome_runs(tmp_path: Path) -> None:
    source = make_source(tmp_path)
    (source / "SingletonLock").symlink_to(f"testhost-{os.getpid()}")

    with pytest.raises(ChromeRunningError):
        import_cookies(source, "Default", tmp_path / "chrome-profile")
    assert not (tmp_path / "chrome-profile").exists()


def test_import_ignores_stale_singleton_lock(tmp_path: Path) -> None:
    source = make_source(tmp_path)
    (source / "SingletonLock").symlink_to(f"testhost-{dead_pid()}")

    report = import_cookies(source, "Default", tmp_path / "chrome-profile")

    assert [copied.name for copied in report.copied] == ["Cookies", "Cookies-journal"]


def test_reimport_replaces_cookies_and_keeps_local_state(tmp_path: Path) -> None:
    source = make_source(tmp_path)
    max_dir = tmp_path / "chrome-profile"
    import_cookies(source, "Default", max_dir)
    local_state_before = (max_dir / "Local State").read_bytes()

    (source / "Default" / "Cookies").write_bytes(b"fresh-cookies")
    (source / "Default" / "Cookies-journal").unlink()
    report = import_cookies(source, "Default", max_dir)

    destination = max_dir / "Default"
    assert (destination / "Cookies").read_bytes() == b"fresh-cookies"
    assert not (destination / "Cookies-journal").exists()
    assert [copied.name for copied in report.copied] == ["Cookies"]
    assert report.local_state_written is False
    assert (max_dir / "Local State").read_bytes() == local_state_before


def test_import_without_cookies_raises(tmp_path: Path) -> None:
    source = tmp_path / "chrome"
    (source / "Default").mkdir(parents=True)
    (source / "Default" / "History").write_bytes(b"history")

    with pytest.raises(CookiesNotFoundError):
        import_cookies(source, "Default", tmp_path / "chrome-profile")
