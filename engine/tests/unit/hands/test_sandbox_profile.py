"""The shell's sandbox profile builder (task 321)."""

from pathlib import Path

from maxd.hands.output import OutputWindow, exit_header, shell_result
from maxd.hands.sandbox import (
    DENIED_SERVICES,
    SandboxPaths,
    confinement,
    sandbox_paths,
    sandbox_profile,
)

_HOME = Path("/Users/o")
_PATHS = SandboxPaths(
    sealed=(_HOME / "Library/Application Support/Max", Path("/Applications/Max.app")),
    unwritable=(_HOME / "Library/LaunchAgents", _HOME / "src/max/engine"),
    ssh_dir=_HOME / ".ssh",
    ssh_readable=(_HOME / ".ssh/config", _HOME / ".ssh/known_hosts", _HOME / ".ssh/id_ed25519.pub"),
)


def test_the_data_dir_and_app_are_sealed() -> None:
    profile = sandbox_profile(_PATHS, False)
    assert profile.startswith("(version 1)\n(allow default)")
    sealed = next(line for line in profile.splitlines() if line.startswith("(deny file-read* "))
    assert '(subpath "/Users/o/Library/Application Support/Max")' in sealed
    assert '(subpath "/Applications/Max.app")' in sealed


def test_launch_agents_and_engine_code_are_unwritable() -> None:
    profile = sandbox_profile(_PATHS, False)
    assert (
        '(deny file-write* (subpath "/Users/o/Library/LaunchAgents") '
        '(subpath "/Users/o/src/max/engine"))'
    ) in profile


def test_folders_above_them_cannot_be_moved() -> None:
    profile = sandbox_profile(_PATHS, False)
    literal = next(line for line in profile.splitlines() if "(literal " in line and "write" in line)
    for folder in ("/Users/o", "/Users/o/Library", "/Users/o/src/max", "/Applications"):
        assert f'(literal "{folder}")' in literal


def test_ssh_private_keys_are_denied_and_public_files_allowed_back() -> None:
    lines = sandbox_profile(_PATHS, False).splitlines()
    deny = lines.index('(deny file-read* file-write* (subpath "/Users/o/.ssh"))')
    allow = next(i for i, line in enumerate(lines) if line.startswith("(allow file-read* "))
    # A later rule wins in a sandbox profile, so the allow must follow the deny.
    assert allow > deny
    assert '(literal "/Users/o/.ssh/id_ed25519.pub")' in lines[allow]
    assert "id_ed25519)" not in lines[allow]


def test_launch_services_pasteboard_jobs_and_security_are_denied() -> None:
    profile = sandbox_profile(_PATHS, False)
    assert "(deny lsopen)" in profile
    for service in DENIED_SERVICES:
        assert f'(global-name "{service}")' in profile
    assert '(global-name "com.apple.coreservices.launchservicesd")' in profile
    assert '(global-name "com.apple.pasteboard.1")' in profile
    assert "(deny job-creation)" in profile
    assert '(literal "/usr/bin/security")' in profile


def test_only_a_tainted_profile_closes_the_network() -> None:
    assert "network" not in sandbox_profile(_PATHS, False)
    tainted = sandbox_profile(_PATHS, True)
    assert "(deny network*)" in tainted
    assert '(global-name "com.apple.dnssd.service")' in tainted


def test_quotes_in_a_path_cannot_break_out_of_the_string() -> None:
    odd = SandboxPaths((Path('/tmp/a"b\\c'),), (), Path("/tmp/.ssh"), ())
    assert r'(subpath "/tmp/a\"b\\c")' in sandbox_profile(odd, False)


def test_confinement_starts_the_helper_then_sandbox_exec() -> None:
    words = confinement(Path("/x/max-spawn"), "(version 1)")
    assert words == ("/x/max-spawn", "/usr/bin/sandbox-exec", "-p", "(version 1)")


def test_sandbox_paths_resolve_links(tmp_path: Path) -> None:
    real = tmp_path / "real-data"
    real.mkdir()
    link = tmp_path / "data"
    link.symlink_to(real)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "id_rsa.pub").write_text("k")
    paths = sandbox_paths(tmp_path, link, tmp_path / "Max.app", None)
    assert real.resolve() in paths.sealed
    assert (tmp_path / ".ssh" / "id_rsa.pub").resolve() in paths.ssh_readable


def test_output_window_keeps_head_and_tail() -> None:
    window = OutputWindow()
    window.feed(b"a" * (64 * 1024))
    window.feed(b"b" * (300 * 1024))
    window.feed(b"c" * 10)
    text = window.render()
    assert text.startswith("a" * 100)
    assert text.endswith("c" * 10)
    assert f"[... {(300 - 192) * 1024 + 10} bytes omitted ...]" in text
    assert len(text.encode()) < 260 * 1024


def test_a_result_is_masked_and_fenced() -> None:
    text = shell_result("[exit 0 in 0.1s]", "key ghp_abcdefgh123\n", frozenset({"ghp_abcdefgh123"}))
    assert text.startswith("[exit 0 in 0.1s]\n<web_content")
    assert "[redacted]" in text
    assert "ghp_" not in text
    assert shell_result("[exit 0 in 0.1s]", "  \n", frozenset()) == "[exit 0 in 0.1s]"


def test_exit_headers() -> None:
    assert exit_header(0, 1.25, False, 60) == "[exit 0 in 1.2s]"
    assert exit_header(None, 60, True, 60) == "[timed out after 60s; the process group was killed]"
    assert exit_header(-9, 2.0, False, 60) == "[killed after 2.0s]"


def test_every_profile_keeps_other_processes_out_of_reach() -> None:
    """Review finding 7: no signal to, or process info of, maxd or the CLI."""
    for tainted in (False, True):
        profile = sandbox_profile(_PATHS, tainted)
        assert "(deny signal (target others))" in profile
        assert "(deny process-info* (target others))" in profile
    assert '"com.apple.nsurlsessiond"' in sandbox_profile(_PATHS, True)
    assert '"com.apple.nsurlsessiond"' not in sandbox_profile(_PATHS, False)
