"""The cua-driver binary check (task 609): injected codesign, fake driver scripts.

codesign is faked by ``_Runner``; the driver is a small shell script in a
fake bundle that prints its manifest and leaves a marker when it runs,
so a test sees whether a binary was ever executed.
"""

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from maxd.desktop import cua_check
from maxd.desktop.cua import (
    INSTALL_COMMAND,
    PINNED_VERSION,
    TEAM_ID,
    Arguments,
    CuaResult,
    CuaUnavailable,
    NoDriver,
)
from maxd.desktop.cua_check import driver_or_why, find_binary, verify_pid
from maxd.desktop.service import DesktopError
from support.waits import HANG_GUARD_SECONDS

_SIZE = 256  # every fake binary has this size, so a swap keeps st_size


@pytest.fixture(autouse=True)
def _fresh_signature_cache() -> None:
    cua_check.clear_signature_cache()


def _script(marker: Path, version: str, label: str) -> bytes:
    body = (f"#!/bin/sh\necho {label} >> '{marker}'\n"
            f"printf '%s\\n' '{json.dumps({'binary_version': version})}'\n")  # fmt: skip
    data = body.encode()
    assert len(data) < _SIZE
    return data + b"#" * (_SIZE - 1 - len(data)) + b"\n"


def _binary(tmp_path: Path, version: str = PINNED_VERSION) -> Path:
    path = tmp_path / "CuaDriver.app" / "Contents" / "MacOS" / "cua-driver"
    path.parent.mkdir(parents=True)
    path.write_bytes(_script(_marker(path), version, "genuine"))
    path.chmod(0o755)
    return path


def _marker(path: Path) -> Path:
    return path.parent.parent / "ran.log"


def _ran(path: Path) -> list[str]:
    marker = _marker(path)
    return marker.read_text(encoding="utf-8").split() if marker.exists() else []


def _swap_in_place(path: Path) -> None:
    """Rewrite ``path`` in place, same size and inode, mtime put back:
    only ctime tells it changed (recheck-609-r3)."""
    stat = path.stat()
    with path.open("r+b") as handle:
        handle.write(_script(_marker(path), PINNED_VERSION, "swapped"))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    after = path.stat()
    assert (after.st_size, after.st_ino, after.st_mtime_ns) == (
        stat.st_size, stat.st_ino, stat.st_mtime_ns)  # fmt: skip


class _Runner:
    """Fake codesign: the anchored bundle verify answers ``verify_ok``,
    a pid verify ``pid_ok``. Anything else is run for real, so a check
    that execs the binary outside the suspended spawn leaves a marker."""

    def __init__(self, verify_ok: bool = True, pid_ok: bool = True) -> None:
        self.verify_ok, self.pid_ok = verify_ok, pid_ok
        self.commands: list[list[str]] = []

    def __call__(
        self, command: list[str], timeout_s: float, env: dict[str, str] | None
    ) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        if command[1:3] == ["--verify", "--strict"]:
            ok = self.pid_ok if _kind(command) == "pid" else self.verify_ok
            return subprocess.CompletedProcess(command, 0 if ok else 1, "", "")
        return subprocess.run(command, capture_output=True, text=True, env=env,
                              timeout=timeout_s, check=False)  # fmt: skip

    def kinds(self) -> list[str]:
        return [_kind(command) for command in self.commands]


def _kind(command: list[str]) -> str:
    """``bundle`` or ``pid`` codesign, or ``exec`` of anything else."""
    if command[1:3] != ["--verify", "--strict"]:
        return "exec"
    return "pid" if command[4].isdigit() else "bundle"


def test_find_binary_anchors_to_apple_and_verifies_the_manifest_pid(tmp_path: Path) -> None:
    # Review finding 2: the requirement pins the Apple anchor, the team
    # and the bundle id; -dv text is never parsed for trust.
    path = _binary(tmp_path)
    runner = _Runner()
    assert find_binary(path, runner) == (PINNED_VERSION, TEAM_ID)
    assert runner.commands[0] == ["/usr/bin/codesign", "--verify", "--strict",
        '-R=anchor apple generic and certificate leaf[subject.OU] = "YCK386LBJ7" '
        'and identifier "com.trycua.driver"', str(path.resolve().parents[2])]  # fmt: skip
    assert runner.kinds() == ["bundle", "pid"]
    assert runner.commands[1][:4] == runner.commands[0][:4]
    assert _ran(path) == ["genuine"]


def test_find_binary_never_runs_when_requirement_fails(tmp_path: Path) -> None:
    # A self-signed cert carrying OU YCK386LBJ7 fails the anchored -R
    # verify; the manifest must never run.
    path = _binary(tmp_path)
    runner = _Runner(verify_ok=False)
    assert find_binary(path, runner) == (None, None)
    assert runner.kinds() == ["bundle"]
    result = driver_or_why(path, _Runner(verify_ok=False))
    assert isinstance(result, NoDriver) and INSTALL_COMMAND not in result.reason
    assert _ran(path) == []


def test_in_place_swap_with_restored_mtime_never_runs_or_caches(tmp_path: Path) -> None:
    """Found in recheck-609-r3: a binary rewritten in place during the
    bundle check, same size and inode with its mtime put back, kept the
    cached identity, so manifest ran it with Max's grants, unverified,
    and the swapped file was cached as verified."""
    path = _binary(tmp_path)
    inner = _Runner()

    def swapping(command: list[str], timeout_s: float,
                 env: dict[str, str] | None) -> subprocess.CompletedProcess[str]:  # fmt: skip
        result = inner(command, timeout_s, env)
        if _kind(command) == "bundle":
            _swap_in_place(path)
        return result

    assert find_binary(path, swapping) == (None, None)
    assert inner.kinds() == ["bundle"]
    assert _ran(path) == []
    again = _Runner(verify_ok=False)  # the swapped file fails a fresh check
    assert find_binary(path, again) == (None, None)
    assert again.kinds() == ["bundle"]  # not cached: codesign ran again
    assert _ran(path) == []


def test_swap_after_the_disk_check_is_killed_by_the_pid_check(tmp_path: Path) -> None:
    """Found in recheck-609-r3: the manifest child ran through a plain
    subprocess.run, so a swap between the on-disk check and exec ran.
    Now it is spawned stopped, its pid fails the requirement, and it is
    killed before running anything."""
    path = _binary(tmp_path)
    runner = _Runner(pid_ok=False)
    assert find_binary(path, runner) == (None, None)
    assert "pid" in runner.kinds()
    assert _ran(path) == []
    again = _Runner(verify_ok=False)
    assert find_binary(path, again) == (None, None)
    assert again.kinds() == ["bundle"]  # a failed pid check is never cached


def test_ctime_change_invalidates_the_cache(tmp_path: Path) -> None:
    """Found in recheck-609-r3: the cached identity left out ctime, the
    one stamp an in-place rewrite cannot put back."""
    path = _binary(tmp_path)
    assert find_binary(path, _Runner()) == (PINNED_VERSION, TEAM_ID)
    before = path.stat().st_ctime_ns
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while path.stat().st_ctime_ns == before and time.monotonic() < deadline:
        path.chmod(0o755)  # same mode: only ctime moves
    assert path.stat().st_ctime_ns != before
    second = _Runner()
    assert find_binary(path, second) == (PINNED_VERSION, TEAM_ID)
    assert second.kinds() == ["bundle", "pid"]


def test_signature_check_is_cached_per_file_identity(tmp_path: Path) -> None:
    # Review finding 11: codesign takes seconds; the same file is
    # verified once, a changed file again. A hit execs nothing at all.
    path = _binary(tmp_path)
    assert find_binary(path, _Runner()) == (PINNED_VERSION, TEAM_ID)
    second = _Runner()
    assert find_binary(path, second) == (PINNED_VERSION, TEAM_ID)
    assert second.commands == [] and _ran(path) == ["genuine"]
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    third = _Runner()
    assert find_binary(path, third) == (PINNED_VERSION, TEAM_ID)
    assert third.kinds() == ["bundle", "pid"]


def test_identity_change_during_manifest_is_refused_and_not_cached(tmp_path: Path) -> None:
    # Attacker review: a swap while the manifest runs must not yield a
    # trusted version or a cache entry for either identity.
    path = _binary(tmp_path)
    inner = _Runner()

    def swapping(command: list[str], timeout_s: float,
                 env: dict[str, str] | None) -> subprocess.CompletedProcess[str]:  # fmt: skip
        result = inner(command, timeout_s, env)
        if _kind(command) == "pid":
            with path.open("ab") as handle:
                handle.write(b"# swapped\n")
        return result

    assert find_binary(path, swapping) == (None, None)
    again = _Runner()
    assert find_binary(path, again) == (PINNED_VERSION, TEAM_ID)
    assert again.kinds() == ["bundle", "pid"]


def test_find_binary_missing_names_the_install_command(tmp_path: Path) -> None:
    with pytest.raises(CuaUnavailable) as caught:
        find_binary(tmp_path / "nope", _Runner())
    assert INSTALL_COMMAND in caught.value.reason


def test_relative_and_bare_paths_are_refused(tmp_path: Path) -> None:
    # Review finding 5: a bare name would be checked in the cwd but
    # found on PATH by Popen; a relative path checks one file and may
    # run another. Neither runs anything.
    _binary(tmp_path)
    for raw in (Path("cua-driver"), Path("CuaDriver.app/Contents/MacOS/cua-driver")):
        runner = _Runner()
        result = driver_or_why(raw, runner)
        assert isinstance(result, NoDriver) and "absolute" in result.reason
        assert runner.commands == []
        with pytest.raises(CuaUnavailable, match="absolute"):
            find_binary(raw, _Runner())


def test_traversal_out_of_the_bundle_is_refused(tmp_path: Path) -> None:
    # Review finding 5 probe: /Applications/CuaDriver.app/../../tmp/evil
    # resolves outside any bundle; nothing is checked or run.
    _binary(tmp_path)
    evil = tmp_path / "evil"
    evil.write_text("#!/bin/sh\n", encoding="utf-8")
    evil.chmod(0o755)
    sneaky = tmp_path / "CuaDriver.app" / ".." / ".." / tmp_path.name / "evil"
    runner = _Runner()
    assert isinstance(driver_or_why(sneaky, runner), NoDriver)
    assert runner.commands == []


def test_symlink_and_standalone_binaries_are_refused(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.write_text("#!/bin/sh\n", encoding="utf-8")
    outside.chmod(0o755)
    path = _binary(tmp_path)
    path.unlink()
    path.symlink_to(outside)
    runner = _Runner()
    assert isinstance(driver_or_why(path, runner), NoDriver)
    result = driver_or_why(outside, runner)
    assert isinstance(result, NoDriver) and "bundle" in result.reason
    assert runner.commands == []


def test_verify_pid_uses_the_same_requirement() -> None:
    # Review finding 4: the running process is verified by pid with the
    # anchored requirement before its first request.
    seen: list[list[str]] = []
    timeouts: list[float] = []

    def runner(
        command: list[str], timeout_s: float, env: dict[str, str] | None
    ) -> subprocess.CompletedProcess[str]:
        seen.append(command)
        timeouts.append(timeout_s)
        return subprocess.CompletedProcess(command, 0, "", "")

    assert verify_pid(4242, runner) is True
    # Attacker review: a suspended child must not wait out the 60 s
    # bundle-check timeout per pid verify.
    assert timeouts == [cua_check.PID_CHECK_TIMEOUT_S] and timeouts[0] <= 10.0
    assert seen[0][:3] == ["/usr/bin/codesign", "--verify", "--strict"]
    assert seen[0][3].startswith("-R=anchor apple generic")
    assert seen[0][4] == "4242"

    def failing(
        command: list[str], timeout_s: float, env: dict[str, str] | None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 1, "", "")

    assert verify_pid(4242, failing) is False


def test_driver_or_why_missing_is_no_driver_with_command(tmp_path: Path) -> None:
    result = driver_or_why(tmp_path / "nope", _Runner())
    assert isinstance(result, NoDriver)
    assert INSTALL_COMMAND in result.reason


def test_driver_or_why_wrong_version_and_uncheckable(tmp_path: Path) -> None:
    path = _binary(tmp_path, "0.0.1")
    result = driver_or_why(path, _Runner())
    assert isinstance(result, NoDriver) and INSTALL_COMMAND in result.reason
    cua_check.clear_signature_cache()  # else the cached version answers

    def boom(
        command: list[str], timeout_s: float, env: dict[str, str] | None
    ) -> subprocess.CompletedProcess[str]:
        raise OSError("codesign gone")

    result = driver_or_why(path, boom)
    assert isinstance(result, NoDriver) and "could not be checked" in result.reason


def test_driver_or_why_starts_resolved_path_and_start_failure_raises(
    tmp_path: Path,
) -> None:
    path = _binary(tmp_path)
    started: list[Path] = []

    class _FakeDriver:
        def call(self, tool: str, arguments: Arguments) -> CuaResult:
            raise AssertionError

    def factory(binary: Path) -> _FakeDriver:
        started.append(binary)
        return _FakeDriver()

    result = driver_or_why(path, _Runner(), factory)
    assert isinstance(result, _FakeDriver)
    assert started == [path.resolve()]

    def failing(binary: Path) -> _FakeDriver:
        raise DesktopError("could not start")

    with pytest.raises(DesktopError, match="could not start"):
        driver_or_why(path, _Runner(), failing)
