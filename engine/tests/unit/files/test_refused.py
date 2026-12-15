"""The refused list: the provider CLI, Max's runtime, credential stores, browser data
and Max.app bundles (task 322 review: F2, L1, L2, L4)."""

from pathlib import Path

import pytest

from maxd.files.bundle import bundle_of
from maxd.files.paths import FileRoots, change_refused, classify_path, expand_path, file_roots
from maxd.files.refused import HOME_REFUSED, ProtectedPaths
from maxd.shell.sandbox import sealed_paths


class _Mac:
    """A temp home plus a fake CLI install, uv Python, venv, engine and running bundle."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.home = root / "home"
        self.data = root / "elsewhere" / "data"
        self.workspace = self.home / "Max"
        versions = self.home / ".local" / "share" / "claude" / "versions"
        for folder in (self.data, self.workspace, versions, self.home / ".local" / "bin"):
            folder.mkdir(parents=True)
        (versions / "2.1.0").write_text("binary")
        self.cli = self.home / ".local" / "bin" / "claude"
        self.cli.symlink_to(versions / "2.1.0")
        self.base_python = self.home / ".local" / "share" / "uv" / "python" / "cpython-3.13"
        self.venv = root / "checkout" / "engine" / ".venv"
        self.engine = root / "checkout" / "engine" / "src" / "maxd"
        self.bundle = root / "Builds" / "Max.app"
        self.config = root / "claude-config"
        for folder in (self.base_python, self.venv / "bin", self.engine, self.bundle, self.config):
            folder.mkdir(parents=True)

    def roots(self) -> FileRoots:
        protected = ProtectedPaths(
            provider_cli=self.cli,
            provider_config=self.config,
            interpreter=(self.venv, self.base_python, self.venv / "bin"),
            engine=self.engine,
            app_bundle=self.bundle,
        )
        return file_roots(self.home, self.data, self.workspace, protected)

    def kind(self, path: Path) -> str:
        return classify_path(expand_path(str(path), self.home, self.workspace), self.roots())

    def changeable(self, path: Path) -> bool:
        resolved = expand_path(str(path), self.home, self.workspace)
        return not change_refused(resolved, self.roots())


@pytest.fixture
def mac(tmp_path: Path) -> _Mac:
    return _Mac(tmp_path)


def test_the_provider_cli_its_install_and_its_config_are_refused(mac: _Mac) -> None:
    for path in (
        mac.home / ".claude" / "settings.json",
        mac.home / ".claude" / "CLAUDE.md",
        mac.home / ".claude" / "agents" / "x.md",
        mac.home / ".claude.json",
        mac.cli,
        mac.home / ".local" / "share" / "claude" / "versions" / "2.2.0",
        mac.config / "settings.json",
    ):
        assert mac.kind(path) == "refused", path


def test_maxd_interpreter_its_base_python_and_its_code_are_refused(mac: _Mac) -> None:
    for path in (
        mac.base_python / "lib" / "python3.13" / "site.py",
        mac.venv / "lib" / "python3.13" / "site-packages" / "evil.pth",
        mac.engine / "main.py",
    ):
        assert mac.kind(path) == "refused", path
    assert mac.kind(mac.root / "checkout" / "README.md") == "outside"


def test_every_home_entry_is_refused(mac: _Mac) -> None:
    for relative in HOME_REFUSED:
        assert mac.kind(mac.home / relative / "inner") == "refused", relative
        assert mac.kind(mac.home / relative) == "refused", relative


def test_credential_stores_and_browser_data_are_refused(mac: _Mac) -> None:
    for relative in (
        ".config/gh/hosts.yml",
        ".aws/credentials",
        ".netrc",
        ".npmrc",
        ".docker/config.json",
        ".gnupg/private-keys-v1.d/a.key",
        ".kube/config",
        "Library/Application Support/Google/Chrome/Default/Cookies",
        "Library/Application Support/Firefox/Profiles/x/logins.json",
        "Library/Application Support/Arc/User Data/Default/Login Data",
        "Library/Application Support/BraveSoftware/Brave-Browser/Default/Cookies",
        "Library/Application Support/Microsoft Edge/Default/Cookies",
        "Library/Safari/History.db",
        "Library/Cookies/Cookies.binarycookies",
        "Library/Messages/chat.db",
        "Library/Mail/V10/x.emlx",
        "Library/Keychains/login.keychain-db",
    ):
        assert mac.kind(mac.home / relative) == "refused", relative
    # Neighbours stay usable.
    assert mac.kind(mac.home / ".config" / "git" / "config") == "outside"
    assert mac.kind(mac.home / ".docker" / "contexts" / "meta.json") == "refused"


def test_max_data_and_every_max_app_are_refused(mac: _Mac) -> None:
    """MAX_DATA_DIR may point elsewhere; MaxAgent still runs maxd from the default."""
    default = mac.home / "Library" / "Application Support" / "Max"
    assert mac.kind(default / "engine" / ".venv" / "bin" / "maxd") == "refused"
    assert mac.kind(mac.data / "maxd.sqlite3") == "refused"
    for bundle in (
        mac.home / "Applications" / "Max.app",
        mac.bundle,
        mac.root / "DerivedData" / "Build" / "Products" / "Debug" / "max.APP",
        Path("/Applications/Max.app"),
    ):
        assert mac.kind(bundle / "Contents" / "Info.plist") == "refused", bundle


def test_ssh_is_read_but_never_changed(mac: _Mac) -> None:
    ssh = mac.home / ".ssh"
    ssh.mkdir()
    for name in ("config", "known_hosts", "id_ed25519.pub"):
        assert mac.kind(ssh / name) == "outside", name
        assert not mac.changeable(ssh / name), name
    assert mac.changeable(mac.home / "notes.txt")


def test_the_running_bundle_is_read_from_maxagent_s_path() -> None:
    agent = "/Applications/Max.app/Contents/Library/LoginItems/MaxAgent.app/Contents/MacOS/MaxAgent"
    assert bundle_of(agent) == Path("/Applications/Max.app")
    assert bundle_of("/bin/zsh") is None
    assert bundle_of("/Contents/Library/LoginItems/MaxAgent.app/x") is None


def test_every_path_the_shell_sandbox_seals_is_refused(mac: _Mac) -> None:
    """Task 322 security review: the file tools refused fewer places than
    the shell sandbox seals, so a tainted chat could read ~/.git-credentials
    with file_read and send it out. One shared list now feeds both."""
    for sealed in sealed_paths(mac.home, mac.data):
        assert mac.kind(sealed) == "refused", sealed
        assert mac.kind(sealed / "inner") == "refused", sealed
