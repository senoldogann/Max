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
    InvalidSourceProfileError,
    MaxProfileHeldError,
    import_cookies,
    marker_path,
    parse_local_state,
    read_keychain_mode,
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


def test_import_copies_local_storage_sidecars_and_marks_system(tmp_path: Path) -> None:
    source = make_source(tmp_path)
    profile = source / "Default"
    (profile / "Cookies-wal").write_bytes(b"wal-bytes")
    (profile / "Cookies-shm").write_bytes(b"shm-bytes")
    storage = profile / "Local Storage" / "leveldb"
    storage.mkdir(parents=True)
    (storage / "000003.log").write_bytes(b"storage-bytes")
    (profile / "Local Storage" / "leveldb" / "CURRENT").write_bytes(b"MANIFEST-000001")
    max_dir = tmp_path / "chrome-profile"

    report = import_cookies(source, "Default", max_dir)

    destination = max_dir / "Default"
    assert [copied.name for copied in report.copied] == [
        "Cookies",
        "Cookies-journal",
        "Cookies-wal",
        "Cookies-shm",
    ]
    assert (destination / "Local Storage" / "leveldb" / "000003.log").read_bytes() == (
        b"storage-bytes"
    )
    assert report.local_storage_bytes == len(b"storage-bytes") + len(b"MANIFEST-000001")
    assert marker_path(max_dir).read_text(encoding="utf-8") == "system\n"
    assert read_keychain_mode(max_dir, None) == "system"
    assert report.staging_left is None
    assert not (max_dir / ".max-import-staging").exists()


def test_reimport_clears_local_storage_the_source_no_longer_has(tmp_path: Path) -> None:
    source = make_source(tmp_path)
    storage = source / "Default" / "Local Storage"
    storage.mkdir()
    (storage / "data").write_bytes(b"old-storage")
    max_dir = tmp_path / "chrome-profile"
    import_cookies(source, "Default", max_dir)
    assert (max_dir / "Default" / "Local Storage" / "data").exists()

    (storage / "data").unlink()
    storage.rmdir()
    report = import_cookies(source, "Default", max_dir)

    assert report.local_storage_bytes == 0
    assert not (max_dir / "Default" / "Local Storage").exists()


def test_import_refuses_a_traversing_profile_name(tmp_path: Path) -> None:
    source = make_source(tmp_path)
    for bad in ("../Default", "Default/..", "..", ".", "", "/etc", "a\\b"):
        with pytest.raises(InvalidSourceProfileError):
            import_cookies(source, bad, tmp_path / "chrome-profile")
    assert not (tmp_path / "chrome-profile").exists()


def test_import_refuses_while_max_profile_is_held(tmp_path: Path) -> None:
    source = make_source(tmp_path)
    max_dir = tmp_path / "chrome-profile"
    max_dir.mkdir()
    (max_dir / "SingletonLock").symlink_to(f"testhost-{os.getpid()}")

    with pytest.raises(MaxProfileHeldError):
        import_cookies(source, "Default", max_dir)
    assert not (max_dir / "Default").exists()


def test_import_without_cookies_raises(tmp_path: Path) -> None:
    source = tmp_path / "chrome"
    (source / "Default").mkdir(parents=True)
    (source / "Default" / "History").write_bytes(b"history")

    with pytest.raises(CookiesNotFoundError):
        import_cookies(source, "Default", tmp_path / "chrome-profile")
