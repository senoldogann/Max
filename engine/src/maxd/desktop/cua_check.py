"""The cua-driver binary check (task 609).

Split from :mod:`maxd.desktop.cua` (builders and parsers). Before Max
uses the driver, the bundle is verified against the anchored
requirement and the binary's ``manifest`` names its version. The
manifest child runs Max's privacy grants like the daemon does, so it is
spawned suspended and verified by pid exactly like the daemon and the
proxy (:mod:`maxd.desktop.cua_spawn`): a binary swapped in place after
the bundle check never runs (recheck-609-r3).
"""

import logging
import os
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

from maxd.desktop.cua import (
    CHECK_TIMEOUT_S,
    DESIGNATED_REQUIREMENT,
    INSTALL_COMMAND,
    PID_CHECK_TIMEOUT_S,
    TEAM_ID,
    BackgroundDriver,
    CuaUnavailable,
    NoDriver,
    child_env,
    refusal_of,
    version_of,
)
from maxd.desktop.cua_spawn import run_verified
from maxd.desktop.service import DesktopError

logger = logging.getLogger(__name__)

#: Runs one codesign command; injected so unit tests never exec codesign.
type Runner = Callable[[list[str], float, dict[str, str] | None], CompletedProcess[str]]


def _run(cmd: list[str], timeout: float, env: dict[str, str] | None) -> CompletedProcess[str]:
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, check=False, env=env
    )


def _signed_path(path: Path) -> Path | None:
    """The ``.app`` bundle carrying the signature, else ``None``."""
    return next((parent for parent in path.parents if parent.suffix == ".app"), None)


def _missing(path: Path) -> CuaUnavailable:
    return CuaUnavailable(f"cua-driver not installed at {path}; install: {INSTALL_COMMAND}")


def resolve_driver_path(path: Path) -> Path:
    """The one path checked and later executed: absolute, resolved once,
    inside the verified bundle (finding 5: a bare name is checked in the cwd
    but found on PATH; ``CuaDriver.app/../../tmp/evil`` runs another file)."""
    if not path.is_absolute():
        raise CuaUnavailable(f"cua-driver path {path} is not absolute; use the full path")
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise _missing(path) from None
    if not resolved.is_file() or not os.access(resolved, os.X_OK):
        raise _missing(path)
    bundle = _signed_path(resolved)
    if bundle is None or not resolved.is_relative_to(bundle):
        raise CuaUnavailable(f"cua-driver at {resolved} is not inside an app bundle")
    return resolved


type Identity = tuple[str, int, int, int, int]

#: Passed checks per (resolved path, size, mtime, inode, ctime): codesign
#: took 4 to 8 s, so one file is not re-verified (finding 11). The
#: (version, team) is cached too: a hit execs nothing. ctime is in the
#: key because size, mtime and inode survive an in-place rewrite plus
#: ``os.utime``; ctime cannot be set back (recheck-609-r3).
_verified: dict[Identity, tuple[str, str]] = {}
_verified_lock = threading.Lock()


def clear_signature_cache() -> None:
    with _verified_lock:
        _verified.clear()


def _identity(path: Path) -> Identity:
    stat = path.stat()
    return str(path), stat.st_size, stat.st_mtime_ns, stat.st_ino, stat.st_ctime_ns


def _verify_command(target: str) -> list[str]:
    return ["/usr/bin/codesign", "--verify", "--strict",
            f"-R={DESIGNATED_REQUIREMENT}", target]  # fmt: skip


def verify_pid(pid: int, runner: Runner = _run) -> bool:
    """Whether running ``pid`` is the signed driver (finding 4: the
    binary can be swapped between check and exec)."""
    try:
        result = runner(_verify_command(str(pid)), PID_CHECK_TIMEOUT_S, None)
    except (OSError, subprocess.TimeoutExpired) as error:
        logger.warning("cua-driver pid %s could not be verified: %s", pid, error)
        return False
    return result.returncode == 0


def find_binary(
    path: Path, runner: Runner = _run, timeout_s: float = CHECK_TIMEOUT_S
) -> tuple[str | None, str | None]:
    """The ``(version, team)`` at ``path``. The bundle is verified
    against the anchored requirement before the binary ever runs; the
    team is then Cua AI's by proof, never parsed from ``-dv``. The
    manifest child is spawned suspended and verified by pid before it
    runs, killed on failure. A failed signature, or a file whose
    identity changes during the check or the manifest run, returns
    ``(None, None)`` for :func:`refusal_of` and is not cached. A cache
    hit runs neither codesign nor manifest."""
    resolved = resolve_driver_path(path)
    bundle = _signed_path(resolved)
    assert bundle is not None  # resolve_driver_path required one
    identity = _identity(resolved)
    with _verified_lock:
        cached = _verified.get(identity)
    if cached is not None:
        return cached

    def unchanged() -> bool:
        try:
            return _identity(resolved) == identity
        except OSError:
            return False

    try:
        verified = runner(_verify_command(str(bundle)), timeout_s, None)
        if verified.returncode != 0:
            logger.warning("cua-driver at %s failed the signature requirement: %s",
                           bundle, verified.stderr.strip()[:500])  # fmt: skip
            return None, None
        if not unchanged():  # swapped during codesign: never exec it
            logger.warning("cua-driver at %s changed during its signature check", resolved)
            return None, None
        code, stdout = run_verified(
            [str(resolved), "manifest"], child_env(), lambda pid: verify_pid(pid, runner),
            timeout_s,
        )  # fmt: skip
    except DesktopError:  # the stopped manifest child failed its pid check
        logger.warning("cua-driver at %s failed the signature check by pid", resolved)
        return None, None
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CuaUnavailable(f"cua-driver at {path} could not be checked: {error}") from None
    if code != 0:
        raise CuaUnavailable(f"cua-driver at {path} did not report its version")
    if not unchanged():  # swapped during manifest: trust nothing it said
        logger.warning("cua-driver at %s changed while reporting its version", resolved)
        return None, None
    found = (version_of(stdout), TEAM_ID)
    with _verified_lock:
        _verified[identity] = found
    return found


def driver_or_why(
    path: Path,
    runner: Runner = _run,
    factory: Callable[[Path], BackgroundDriver] | None = None,
) -> BackgroundDriver | NoDriver:
    """The driver at ``path``, started, when it is the pinned signed one;
    otherwise why not. The factory gets the resolved path that was checked.
    A start failure raises; the caller caches it as a NoDriver for the
    recheck window (finding 9) instead of paying it on every step."""
    try:
        resolved = resolve_driver_path(path)
        version, team = find_binary(resolved, runner)
    except CuaUnavailable as error:
        return NoDriver(error.reason)
    if refusal := refusal_of(team, version):
        return NoDriver(refusal)
    if factory is None:
        from maxd.desktop.cua_driver import CuaDriver as factory
    return factory(resolved)
