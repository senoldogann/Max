"""Path classification for the file tools: roots and symlink, hard link and case escapes."""

import os
from pathlib import Path

import pytest

from maxd.files.held import SharedFile, held_folder, open_regular
from maxd.files.paths import (
    FileRoots,
    PathClass,
    PathRefused,
    classify_path,
    expand_path,
    file_roots,
    holds_refused,
    within,
)
from maxd.files.refused import ProtectedPaths


class _Home:
    """A temp home with a data dir, a workspace, LaunchAgents, Keychains and ~/.ssh."""

    def __init__(self, root: Path) -> None:
        self.home = root / "home"
        self.data = self.home / "Library" / "Application Support" / "Max"
        self.workspace = self.home / "Max"
        self.checkout = root / "checkout" / "engine"
        for folder in (
            self.data,
            self.workspace,
            self.checkout,
            self.home / "Library" / "LaunchAgents",
            self.home / "Library" / "Keychains",
            self.home / ".ssh",
            self.home / "notes",
        ):
            folder.mkdir(parents=True)
        # The development symlink: the data dir's engine is the checkout.
        (self.data / "engine").symlink_to(self.checkout)
        self.protected = ProtectedPaths(None, None, (), root / "maxd", None)

    def roots(self) -> FileRoots:
        return file_roots(self.home, self.data, self.workspace, self.protected)

    def kind(self, raw: str) -> PathClass:
        return classify_path(expand_path(raw, self.home, self.workspace), self.roots())


@pytest.fixture
def place(tmp_path: Path) -> _Home:
    return _Home(tmp_path)


def test_the_workspace_is_free_and_a_relative_path_lands_in_it(place: _Home) -> None:
    assert place.kind(str(place.workspace / "plan.md")) == "workspace"
    assert place.kind("drafts/plan.md") == "workspace"
    assert place.kind(str(place.workspace)) == "workspace"


def test_the_rest_of_home_is_outside(place: _Home) -> None:
    assert place.kind(str(place.home / "notes" / "a.txt")) == "outside"
    # A sibling whose name starts with the workspace's is not inside it.
    assert place.kind(str(place.home / "Max2" / "a.txt")) == "outside"


def test_the_data_dir_and_the_dev_symlink_target_are_refused(place: _Home) -> None:
    assert place.kind(str(place.data / "maxd.sqlite3")) == "refused"
    assert place.kind(str(place.data / "engine" / "src" / "x.py")) == "refused"
    # The checkout itself, reached without the data dir, by its own path.
    assert place.kind(str(place.checkout / "pyproject.toml")) == "refused"


def test_a_symlink_in_the_workspace_cannot_reach_a_refused_root(place: _Home) -> None:
    (place.workspace / "escape").symlink_to(place.data)
    assert place.kind(str(place.workspace / "escape" / "maxd.sqlite3")) == "refused"
    (place.workspace / "keys").symlink_to(place.home / ".ssh" / "id_ed25519")
    assert place.kind(str(place.workspace / "keys")) == "refused"


def test_a_symlink_out_of_the_workspace_counts_where_it_leads(place: _Home) -> None:
    (place.workspace / "notes").symlink_to(place.home / "notes")
    assert place.kind(str(place.workspace / "notes" / "a.txt")) == "outside"


def test_a_different_letter_case_reaches_the_same_refused_root(place: _Home) -> None:
    assert place.kind(str(place.home / "library" / "launchagents" / "job.plist")) == "refused"
    assert place.kind(str(place.home / ".SSH" / "ID_RSA")) == "refused"
    assert place.kind(str(place.home / "LIBRARY" / "Keychains" / "login.keychain-db")) == "refused"
    assert within(Path("/Users/A/.SSH/id_rsa"), Path("/users/a/.ssh"))
    assert not within(Path("/Users/a/.sshx"), Path("/Users/a/.ssh"))


def test_a_spelling_through_the_data_volume_names_the_same_place(place: _Home) -> None:
    through_data = Path("/System/Volumes/Data") / str(place.data).lstrip("/")
    if not through_data.exists():
        pytest.skip("no Data volume firmlink on this machine")
    assert place.kind(str(through_data / "maxd.sqlite3")) == "refused"


def test_ssh_keeps_public_names_and_refuses_the_rest(place: _Home) -> None:
    ssh = place.home / ".ssh"
    assert place.kind(str(ssh / "id_ed25519.pub")) == "outside"
    assert place.kind(str(ssh / "known_hosts")) == "outside"
    assert place.kind(str(ssh / "id_ed25519")) == "refused"
    assert place.kind(str(ssh / "github")) == "refused"
    assert place.kind(str(ssh)) == "refused"
    assert place.kind(str(ssh / "keys" / "a.pub")) == "refused"


def test_launch_agents_and_where_its_links_lead_are_refused(place: _Home) -> None:
    dotfiles = place.home / "dotfiles"
    dotfiles.mkdir()
    (place.home / "Library" / "LaunchAgents" / "job.plist").symlink_to(dotfiles / "job.plist")
    assert place.kind(str(place.home / "Library" / "LaunchAgents" / "new.plist")) == "refused"
    assert place.kind(str(dotfiles / "job.plist")) == "refused"
    assert place.kind(str(dotfiles / "other.plist")) == "outside"


def test_system_paths_max_app_and_files_by_number_are_refused(place: _Home) -> None:
    for raw in ("/etc/hosts", "/System/Library", "/usr/bin/true", "/Applications/Max.app"):
        assert place.kind(raw) == "refused", raw
    assert place.kind("/.vol/1/2") == "refused"


def test_a_nul_character_names_no_path(place: _Home) -> None:
    with pytest.raises(PathRefused):
        expand_path("a\0b", place.home, place.workspace)


def test_a_folder_above_a_refused_root_holds_it(place: _Home) -> None:
    roots = place.roots()
    assert holds_refused(
        expand_path(str(place.home / "Library"), place.home, place.workspace), roots
    )
    assert holds_refused(expand_path(str(place.home), place.home, place.workspace), roots)
    assert not holds_refused(
        expand_path(str(place.home / "notes"), place.home, place.workspace), roots
    )


def test_a_file_with_a_second_name_is_refused_when_opened(place: _Home) -> None:
    secret = place.data / "maxd.sqlite3"
    secret.write_bytes(b"secret")
    alias = place.workspace / "alias.db"
    os.link(secret, alias)
    # The workspace name classifies as free; the open refuses it.
    assert place.kind(str(alias)) == "workspace"
    folder = held_folder(expand_path(str(place.workspace), place.home, place.workspace))
    try:
        with pytest.raises(SharedFile):
            open_regular(folder, "alias.db")
    finally:
        os.close(folder)


def test_a_tilde_is_the_tools_home_and_another_users_home_is_refused(place: _Home) -> None:
    assert expand_path("~/notes", place.home, place.workspace) == expand_path(
        str(place.home / "notes"), place.home, place.workspace
    )
    assert place.kind("~/.ssh/id_rsa") == "refused"
    with pytest.raises(PathRefused):
        expand_path("~root/.ssh/id_rsa", place.home, place.workspace)
