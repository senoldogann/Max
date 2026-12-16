"""Unit tests: native input refuses protected documents and apps (task 226)."""

from pathlib import Path

import pytest

from maxd.desktop.mac import MacDriver
from maxd.desktop.protected import (
    PROTECTED_APP_BUNDLE_IDS,
    PROTECTED_INPUT_DENIED,
    app_refused,
    document_refused,
    input_refused,
)
from maxd.desktop.service import DesktopError


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "Documents").mkdir()
    return tmp_path


def _refused(document: object, home: Path, data_dir: Path | None = None) -> bool:
    return document_refused(
        document,
        home=home,
        data_dir=data_dir or home / "Library" / "Application Support" / "Max",
    )


def test_a_normal_document_is_allowed(home: Path) -> None:
    note = home / "Documents" / "note.txt"
    assert not _refused(note.as_uri(), home)
    assert not _refused(str(note), home)
    # A sibling whose name merely starts with a protected name is fine.
    assert not _refused(str(home / ".ssh-backup" / "key"), home)


@pytest.mark.parametrize(
    "relative",
    [
        "Library/Application Support/Max/SOUL.md",
        "Library/Application Support/Max/MEMORY.md",
        "Library/Application Support/Max/chrome-profile/Default/Cookies",
        ".ssh/id_ed25519",
        "Library/Keychains/login.keychain-db",
        ".gnupg/private-keys-v1.d/key",
        "Library/Application Support/Google/Chrome/Default/Login Data",
        "Library/Application Support/Firefox/Profiles/x.default/logins.json",
        "Library/Safari/Bookmarks.plist",
    ],
)
def test_protected_documents_are_refused(home: Path, relative: str) -> None:
    assert _refused((home / relative).as_uri(), home)


def test_the_system_folder_is_refused(home: Path) -> None:
    assert _refused("file:///System/Library/CoreServices/Finder.app", home)
    assert _refused("/System", home)


def test_a_folder_containing_a_protected_root_is_allowed(home: Path) -> None:
    # A Finder window on the home folder, on Application Support or on
    # "/" must stay usable: only the root itself or under it is refused.
    assert not _refused(str(home), home)
    assert not _refused(str(home / "Library" / "Application Support"), home)
    assert not _refused("/", home)
    assert _refused(str(home / ".ssh"), home)


def test_a_symlink_into_a_protected_folder_is_refused(home: Path) -> None:
    ssh = home / ".ssh"
    ssh.mkdir()
    (ssh / "config").write_text("Host example\n", encoding="utf-8")
    link = home / "Documents" / "keys"
    link.symlink_to(ssh, target_is_directory=True)
    assert _refused((link / "config").as_uri(), home)


def test_a_dot_dot_escape_is_refused(home: Path) -> None:
    escape = home / "Documents" / ".." / ".ssh" / "config"
    assert _refused(f"file://{escape}", home)


def test_case_does_not_slip_past(home: Path) -> None:
    assert _refused(str(home / ".SSH" / "config"), home)


def test_max_data_dir_override_is_protected(home: Path, tmp_path: Path) -> None:
    custom = tmp_path / "elsewhere" / "Max Data"
    soul = custom / "SOUL.md"
    # Percent-encoded, as AXDocument reports a path with a space.
    assert _refused(soul.as_uri(), home, data_dir=custom)
    # The default data dir stays protected beside the override.
    default_soul = home / "Library" / "Application Support" / "Max" / "SOUL.md"
    assert _refused(default_soul.as_uri(), home, data_dir=custom)


@pytest.mark.parametrize(
    "document",
    [
        None,
        "",
        "Untitled",
        "https://example.com/SOUL.md",
        "about:blank",
        42,
    ],
)
def test_a_non_file_document_is_not_refused(home: Path, document: object) -> None:
    assert not _refused(document, home)


def test_a_file_on_another_host_is_refused(home: Path) -> None:
    assert _refused("file://other-mac/Users/owner/.ssh/config", home)
    assert _refused(f"file://localhost{home}/.ssh/config", home)


@pytest.mark.parametrize("bundle_id", ["com.apple.keychainaccess", "com.apple.Passwords"])
def test_protected_apps_are_always_refused(bundle_id: str, tmp_path: Path) -> None:
    assert bundle_id in PROTECTED_APP_BUNDLE_IDS
    assert app_refused(bundle_id)
    assert not app_refused("com.apple.TextEdit")
    assert not app_refused(None)
    # A focus step is desktop_act too: it never brings a protected app
    # forward, and the refusal is the fixed message, with no typed text.
    with pytest.raises(DesktopError) as caught:
        MacDriver(tmp_path).focus(bundle_id)
    assert str(caught.value) == PROTECTED_INPUT_DENIED


def test_no_focused_window_means_no_document_to_protect(home: Path) -> None:
    # A menu bar extra or the Dock has no focused window and no
    # document; input is allowed once the app-level refusal has run.
    data_dir = home / "Library" / "Application Support" / "Max"
    assert not input_refused("com.apple.dock", None, home, data_dir)
    assert not input_refused("com.apple.TextEdit", None, home, data_dir)
    assert input_refused("com.apple.Passwords", None, home, data_dir)
    soul = data_dir / "SOUL.md"
    assert input_refused("com.apple.TextEdit", soul.as_uri(), home, data_dir)


def test_tainted_desktop_input_refuses_the_system_startup_folder(home: Path) -> None:
    """Task 635: protect native document identity outside the user's home too."""
    target = "/Library/LaunchAgents/fixture.plist"
    data_dir = home / "engine-data"
    assert not document_refused(target, home=home, data_dir=data_dir)
    assert document_refused(target, home=home, data_dir=data_dir, tainted=True)
