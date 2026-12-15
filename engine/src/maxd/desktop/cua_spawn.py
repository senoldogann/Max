"""Suspended spawn and pid verification for cua-driver children (task 609).

Split from :mod:`maxd.desktop.cua_driver` (the MCP proxy wire). The
security property lives here: a child is spawned suspended, verified by
pid against the anchored requirement while stopped, and killed on
failure, so no unverified slice of the binary ever runs (the binary can
be swapped between the on-disk check and exec; review finding 4 and the
attacker review).
"""

from __future__ import annotations

import contextlib
import ctypes
import fcntl
import logging
import os
import selectors
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from typing import BinaryIO, cast

from maxd.desktop.service import DesktopError

logger = logging.getLogger(__name__)

#: Verify tries while stopped. A suspended child's image is already
#: exec'd (macOS) or not yet exec'd at all (trampoline), so few tries.
_VERIFY_TRIES = 3
#: How long the trampoline shell may take to stop itself.
_STOP_TIMEOUT_S = 5.0
# Darwin spawn.h: START_SUSPENDED, SETSIGDEF, SETSIGMASK, CLOEXEC_DEFAULT.
_SPAWN_FLAGS = 0x0080 | 0x0004 | 0x0008 | 0x4000


class Child:
    """The Popen surface CuaDriver uses, for a suspended spawn too."""

    def __init__(
        self,
        pid: int,
        stdin: BinaryIO | None,
        stdout: BinaryIO | None,
        *,
        trampoline: bool = False,
        popen: subprocess.Popen[bytes] | None = None,
    ) -> None:
        self.pid, self.stdin, self.stdout = pid, stdin, stdout
        self._trampoline, self._popen = trampoline, popen
        self._returncode: int | None = None

    def poll(self) -> int | None:
        if self._returncode is not None:
            return self._returncode
        if self._popen is not None:
            self._returncode = self._popen.poll()
        else:
            try:
                done, status = os.waitpid(self.pid, os.WNOHANG)
            except ChildProcessError:
                self._returncode = 0
            else:
                self._returncode = os.waitstatus_to_exitcode(status) if done else None
        return self._returncode

    def wait(self, timeout: float | None = None) -> int:
        if self._popen is not None and self._returncode is None:
            return self._popen.wait(timeout)
        deadline = None if timeout is None else time.monotonic() + timeout
        while (code := self.poll()) is None:
            if deadline is not None and time.monotonic() >= deadline:
                assert timeout is not None  # deadline is set only with one
                raise subprocess.TimeoutExpired(str(self.pid), timeout)
            time.sleep(0.01)
        return code

    def wait_stopped(self) -> bool:
        """Wait until a trampoline child has actually stopped itself.

        SIGCONT sent before the shell's SIGSTOP lands is discarded, and
        the child then stays stopped forever (the socket-timeout bug);
        only a confirmed stop makes the verify/SIGCONT order sound. A
        macOS START_SUSPENDED child is stopped from creation. Returns
        False if the child exited or never stopped; the caller kills.
        """
        if not self._trampoline:
            return True
        deadline = time.monotonic() + _STOP_TIMEOUT_S
        while time.monotonic() < deadline:
            try:
                done, status = os.waitpid(self.pid, os.WNOHANG | os.WUNTRACED)
            except ChildProcessError:
                self._returncode = 0
                return False
            if done:
                if os.WIFSTOPPED(status):
                    return True
                self._returncode = os.waitstatus_to_exitcode(status)
                if self._popen is not None:
                    self._popen.returncode = self._returncode
                return False
            time.sleep(0.005)
        return False

    def resume(self) -> None:
        with contextlib.suppress(OSError):
            os.kill(self.pid, signal.SIGCONT)

    def kill(self) -> None:
        self._signal(signal.SIGKILL)

    def terminate(self) -> None:
        self._signal(signal.SIGTERM)

    def _signal(self, sig: signal.Signals) -> None:
        if self.poll() is None:
            with contextlib.suppress(OSError):
                os.kill(self.pid, sig)


def spawn_suspended(
    argv: list[str],
    env: dict[str, str],
    stdin_pipe: bool,
    stdout_fd: int | None,
    stderr_to_stdout: bool,
) -> Child:
    """Spawn ``argv`` suspended; it runs nothing until verified.

    macOS is the deployment target: ``posix_spawn`` with
    START_SUSPENDED, verified while stopped, SIGCONT only on a pass.
    Off macOS there is no codesign to verify with, so a shell
    trampoline stops itself before ``exec`` (same pid, fds and env
    after it) and the same verify-then-SIGCONT order applies; the real
    verify there fails closed with the binary never exec'd. A failed
    suspended spawn never falls back to running the binary unverified.
    """
    if sys.platform == "darwin":
        return _darwin_child(argv, env, stdin_pipe, stdout_fd, stderr_to_stdout)
    return _trampoline_child(argv, env, stdin_pipe, stdout_fd, stderr_to_stdout)


def verify_or_kill(
    child: Child, what: str, verify: Callable[[int], bool], tail: Callable[[], str]
) -> None:
    """Verify ``child`` by pid while it is stopped; SIGCONT only on a
    pass, kill it on failure. Never SIGCONT between retries: that gave
    an unverified binary execution slices (attacker review)."""
    if not child.wait_stopped() and child.poll() is None:
        child.kill()  # alive but never stopped: fail closed, unverified
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(timeout=2)
        raise DesktopError(f"cua-driver's {what} failed the signature check; nothing was sent.")
    try:
        for attempt in range(_VERIFY_TRIES):
            if child.poll() is not None:
                break
            if verify(child.pid):
                child.resume()
                return
            if attempt + 1 < _VERIFY_TRIES:
                time.sleep(0.05)
    except BaseException:
        child.kill()
        raise
    if child.poll() is None:
        child.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(timeout=2)
        raise DesktopError(f"cua-driver's {what} failed the signature check; nothing was sent.")
    logger.warning("cua-driver %s stopped as it started. %s", what, tail())
    raise DesktopError(f"cua-driver's {what} stopped as it started.")


#: A manifest is a few hundred bytes; more is not the driver.
_MAX_OUTPUT = 1 << 20


def run_verified(
    argv: list[str], env: dict[str, str], verify: Callable[[int], bool], timeout_s: float
) -> tuple[int, str]:
    """Run ``argv`` to exit like ``subprocess.run``, but spawned suspended
    and resumed only once ``verify`` passes for its pid; killed otherwise
    (recheck-609-r3: the manifest child ran plain, so a binary swapped in
    place ran with Max's grants). Returns exit code and stdout; raises
    :class:`DesktopError` on a failed verify and ``TimeoutExpired``."""
    child = spawn_suspended(argv, env, False, None, False)
    assert child.stdout is not None  # stdout_fd None asks for a pipe
    deadline = time.monotonic() + timeout_s
    try:
        verify_or_kill(child, "version check", verify, lambda: "")
        chunks: list[bytes] = []
        fd, size = child.stdout.fileno(), 0
        with selectors.DefaultSelector() as selector:
            selector.register(fd, selectors.EVENT_READ)
            while (left := deadline - time.monotonic()) > 0 and size <= _MAX_OUTPUT:
                if not selector.select(left):
                    continue
                if not (chunk := os.read(fd, 65536)):
                    break
                chunks.append(chunk)
                size += len(chunk)
            else:
                if size > _MAX_OUTPUT:
                    raise OSError(f"more than {_MAX_OUTPUT} bytes of output")
                raise subprocess.TimeoutExpired(argv, timeout_s)
        code = child.wait(timeout=max(0.0, deadline - time.monotonic()))
    except BaseException:
        child.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(timeout=2)
        raise
    finally:
        child.stdout.close()
    return code, b"".join(chunks).decode(errors="replace")


def _trampoline_child(
    argv: list[str],
    env: dict[str, str],
    stdin_pipe: bool,
    stdout_fd: int | None,
    stderr_to_stdout: bool,
) -> Child:
    argv = ["/bin/sh", "-c", 'kill -STOP $$; exec "$@"', "max-cua", *argv]
    process = subprocess.Popen(
        argv,
        env=env,
        stdin=subprocess.PIPE if stdin_pipe else subprocess.DEVNULL,
        stdout=subprocess.PIPE if stdout_fd is None else stdout_fd,
        stderr=subprocess.STDOUT if stderr_to_stdout else subprocess.DEVNULL,
    )
    return Child(
        process.pid,
        cast(BinaryIO | None, process.stdin),
        cast(BinaryIO | None, process.stdout),
        trampoline=True,
        popen=process,
    )


def _above_stdio(fd: int) -> int:
    """``fd`` moved above 2, so dup2 actions cannot collide with stdio."""
    if fd <= 2:
        moved = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 3)
        os.close(fd)
        return moved
    return fd


def _darwin_child(
    argv: list[str],
    env: dict[str, str],
    stdin_pipe: bool,
    stdout_fd: int | None,
    stderr_to_stdout: bool,
) -> Child:
    """``argv`` via posix_spawn START_SUSPENDED; pipes for the proxy, the
    log fd for serve. The child runs nothing until SIGCONT."""
    devnull = _above_stdio(os.open(os.devnull, os.O_RDWR))
    stdin_r = stdin_w = stdout_r = stdout_w = -1
    out_source = -1
    try:
        if stdin_pipe:
            stdin_r, stdin_w = (_above_stdio(fd) for fd in os.pipe())
        if stdout_fd is None:
            stdout_r, stdout_w = (_above_stdio(fd) for fd in os.pipe())
        out_source = stdout_w if stdout_fd is None else _above_stdio(stdout_fd)
        dup2s = [
            (stdin_r if stdin_pipe else devnull, 0),
            (out_source, 1),
            (out_source if stderr_to_stdout else devnull, 2),
        ]
        closes = [
            fd for fd in {devnull, stdin_r, stdin_w, stdout_r, stdout_w, out_source} if fd >= 0
        ]
        pid = _posix_spawn_suspended(argv, env, dup2s, closes)
    except BaseException:
        for fd in (devnull, stdin_r, stdin_w, stdout_r, stdout_w, out_source):
            if fd >= 0 and fd != stdout_fd:
                with contextlib.suppress(OSError):
                    os.close(fd)
        raise
    for fd in (devnull, stdin_r, stdout_w):  # the child's ends, and /dev/null
        if fd >= 0:
            os.close(fd)
    if stdout_fd is not None and out_source != stdout_fd:
        os.close(out_source)
    stdin = os.fdopen(stdin_w, "wb", buffering=0) if stdin_pipe else None
    stdout = os.fdopen(stdout_r, "rb", buffering=0) if stdout_fd is None else None
    return Child(pid, stdin, stdout)


def _libc_spawn() -> ctypes.CDLL:
    """libSystem with the posix_spawn signatures declared."""
    libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    void, integer = ctypes.c_void_p, ctypes.c_int
    specs: dict[str, list[object]] = {
        "posix_spawn": [void, ctypes.c_char_p, void, void, void, void],
        "posix_spawnattr_setflags": [void, ctypes.c_short],
        "posix_spawn_file_actions_adddup2": [void, integer, integer],
        "posix_spawn_file_actions_addclose": [void, integer],
        "sigaddset": [void, integer],
    }
    for name in (
        "posix_spawnattr_init",
        "posix_spawnattr_destroy",
        "sigemptyset",
        "posix_spawnattr_setsigdefault",
        "posix_spawnattr_setsigmask",
        "posix_spawn_file_actions_init",
        "posix_spawn_file_actions_destroy",
    ):
        specs[name] = [void, void] if "setsig" in name else [void]
    for name, argtypes in specs.items():
        function = getattr(libc, name)
        function.argtypes, function.restype = argtypes, integer
    return libc


def _posix_spawn_suspended(
    argv: list[str], env: dict[str, str], dup2s: list[tuple[int, int]], closes: list[int]
) -> int:
    """One suspended posix_spawn; raises OSError, never runs the child."""
    libc = _libc_spawn()

    def check(code: int, what: str) -> None:
        if code:
            raise OSError(code, f"{what}: {os.strerror(code)}")

    # Opaque Darwin structs in oversized zeroed buffers (attr < 512 B,
    # actions < 64 B); only libSystem reads or writes them.
    attr, actions = (ctypes.c_void_p * 512)(), (ctypes.c_void_p * 128)()
    attr_p, actions_p = ctypes.addressof(attr), ctypes.addressof(actions)
    default_set, empty_set = ctypes.c_uint32(0), ctypes.c_uint32(0)
    check(libc.posix_spawnattr_init(attr_p), "posix_spawnattr_init")
    try:
        check(libc.posix_spawn_file_actions_init(actions_p), "file_actions_init")
        try:
            for sigset in (default_set, empty_set):
                check(libc.sigemptyset(ctypes.addressof(sigset)), "sigemptyset")
            for sig in (signal.SIGPIPE, signal.SIGXFSZ):  # as Popen restores
                check(libc.sigaddset(ctypes.addressof(default_set), int(sig)), "sigaddset")
            check(
                libc.posix_spawnattr_setsigdefault(attr_p, ctypes.addressof(default_set)),
                "setsigdefault",
            )
            check(
                libc.posix_spawnattr_setsigmask(attr_p, ctypes.addressof(empty_set)),
                "setsigmask",
            )
            check(libc.posix_spawnattr_setflags(attr_p, _SPAWN_FLAGS), "setflags")
            for source, target in dup2s:
                check(libc.posix_spawn_file_actions_adddup2(actions_p, source, target), "adddup2")
            for fd in closes:
                check(libc.posix_spawn_file_actions_addclose(actions_p, fd), "addclose")
            argv_bytes = [arg.encode() for arg in argv]
            env_bytes = [f"{name}={value}".encode() for name, value in env.items()]
            argv_c = (ctypes.c_char_p * (len(argv_bytes) + 1))(*argv_bytes, None)
            env_c = (ctypes.c_char_p * (len(env_bytes) + 1))(*env_bytes, None)
            pid = ctypes.c_int(0)
            check(
                libc.posix_spawn(
                    ctypes.addressof(pid),
                    argv_bytes[0],
                    actions_p,
                    attr_p,
                    ctypes.addressof(argv_c),
                    ctypes.addressof(env_c),
                ),
                "posix_spawn",
            )
            return pid.value
        finally:
            libc.posix_spawn_file_actions_destroy(actions_p)
    finally:
        libc.posix_spawnattr_destroy(attr_p)
