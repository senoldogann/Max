"""The cua-driver daemon and its MCP proxy wire (task 609).

Split from :mod:`maxd.desktop.cua` (builders, parsers, binary check);
the suspended spawn and pid verification live in
:mod:`maxd.desktop.cua_spawn`."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import selectors
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

from maxd.desktop.cua import (
    CALL_TIMEOUT_S,
    SESSION,
    START_TIMEOUT_S,
    Arguments,
    CuaResult,
    DriverRefused,
    child_env,
    result_of,
    safe_token,
    session_ended,
)
from maxd.desktop.cua_check import verify_pid as _real_verify_pid
from maxd.desktop.cua_spawn import Child, spawn_suspended, verify_or_kill
from maxd.desktop.service import DesktopError

logger = logging.getLogger(__name__)

_PROTOCOL = "2025-06-18"
_SOCKET_ROOT = "/tmp"  # a Unix socket path must fit in sun_path
_TAIL = 2000


class CuaDriver:
    """A cua-driver daemon of Max's own and its MCP proxy; one call at a time.

    Each child is spawned suspended (macOS) and verified by pid against
    the anchored requirement before it runs at all, and killed on failure:
    the binary can be swapped between the on-disk check and exec (finding
    4), and no unverified slice may run (attacker review). A call that
    fails on the way closes both; a refusal before sending raises
    :class:`DriverRefused`. Driver text is logged, never surfaced (8).
    """

    def __init__(
        self,
        binary: Path,
        start_timeout_s: float = START_TIMEOUT_S,
        call_timeout_s: float = CALL_TIMEOUT_S,
        verify_pid: Callable[[int], bool] | None = None,
    ) -> None:
        self._call_timeout_s = call_timeout_s
        self._verify_pid = verify_pid or _real_verify_pid
        self._lock = threading.Lock()
        self._next_id = 0
        self._buffer = b""
        self._closed = False
        self._folder = Path(tempfile.mkdtemp(prefix="maxcua.", dir=_SOCKET_ROOT))
        socket = self._folder / "s"
        env = child_env()
        self._serve_log = self._folder / "serve.log"
        self._proxy: Child | None = None
        self._serve: Child | None = None
        try:
            with self._serve_log.open("wb") as log:
                self._serve = spawn_suspended(
                    [str(binary), "serve", "--embedded", "--no-overlay",
                     "--socket", str(socket)], env, False, log.fileno(), True)  # fmt: skip
            verify_or_kill(self._serve, "daemon", self._verify_pid, self._tail)
            self._await_socket(socket, start_timeout_s)
            self._proxy = spawn_suspended(
                [str(binary), "mcp", "--embedded", "--socket", str(socket)],
                env, True, None, False)  # fmt: skip
            verify_or_kill(self._proxy, "proxy", self._verify_pid, self._tail)
            self._request(
                "initialize",
                {
                    "protocolVersion": _PROTOCOL,
                    "capabilities": {},
                    "clientInfo": {"name": "max", "version": "1"},
                },
                start_timeout_s,
            )
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except OSError as error:
            logger.warning("cua-driver could not start: %s", error)
            self.close()
            raise DesktopError("cua-driver could not start.") from None
        except BaseException:
            self.close()
            raise

    @property
    def socket_dir(self) -> Path:
        """The private folder holding the serve socket and log."""
        return self._folder

    @property
    def alive(self) -> bool:
        return (
            not self._closed
            and self._serve is not None
            and self._serve.poll() is None
            and self._proxy is not None
            and self._proxy.poll() is None
        )

    def call(self, tool: str, arguments: Arguments) -> CuaResult:
        """Call one tool; a session the driver ended is revived once and the
        call retried once, since the rejection sent nothing of it."""
        result = self._call_once(tool, arguments)
        if result.is_error and session_ended(result.text):
            revived = self._call_once("start_session", {"session": SESSION})
            if revived.is_error:
                logger.warning("cua-driver session revive failed: %s", revived.text[:500])
                self.close()
                raise DesktopError(
                    f"cua-driver ended Max's session and did not start it again; "
                    f"nothing of {tool} was sent."
                )
            result = self._call_once(tool, arguments)
        if result.is_error and result.effect == "refused":
            logger.warning("cua-driver refused %s: %s", tool, result.text[:500])
            code = safe_token(result.code)
            raise DriverRefused(
                f"cua-driver refused {tool} before sending it.",
                code if code != "unrecognized" else "refused",
            )
        if result.is_error:
            logger.warning("cua-driver could not do %s: %s", tool, result.text[:500])
            self.close()
            raise DesktopError(f"cua-driver could not do {tool}.")
        return result

    def _call_once(self, tool: str, arguments: Arguments) -> CuaResult:
        with self._lock:
            if not self.alive:
                raise DriverRefused("cua-driver is not running; nothing was sent.", "not_running")
            try:
                message = self._request(
                    "tools/call",
                    {"name": tool, "arguments": dict(arguments)},
                    self._call_timeout_s,
                )
            except DesktopError:
                self.close()
                raise
        if message.get("error") is not None:
            logger.warning("cua-driver JSON-RPC error for %s: %s", tool, str(message)[:500])
            self.close()
            raise DesktopError(f"cua-driver refused the call of {tool}.")
        raw_payload = message.get("result")
        if not isinstance(raw_payload, Mapping):
            self.close()
            raise DesktopError(f"cua-driver answered {tool} without a result.")
        payload = cast(Mapping[str, object], raw_payload)
        text, route, effect, code = result_of(payload)
        structured = payload.get("structuredContent")
        facts: Mapping[str, object] = (
            cast(Mapping[str, object], structured) if isinstance(structured, Mapping) else {}
        )
        return CuaResult(text, payload.get("isError") is True, route, effect, code, facts)

    def stop_serve(self) -> None:
        """Stop serve (and the proxy) after a batch, so the socket in
        ``/tmp/maxcua.*`` cannot be driven between batches by another
        process of the same user (review finding 17). The driver is
        unusable afterwards; resolve a fresh one for the next batch.
        Idempotent, like :meth:`close`."""
        self.close()

    def close(self) -> None:
        self._closed = True
        for process in (self._proxy, self._serve):
            if process is None or process.poll() is not None:
                continue
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        if self._proxy is not None and self._proxy.stdin is not None:
            with contextlib.suppress(OSError):
                self._proxy.stdin.close()
        shutil.rmtree(self._folder, ignore_errors=True)

    def _tail(self) -> str:
        try:
            return self._serve_log.read_text(encoding="utf-8", errors="replace")[-_TAIL:]
        except FileNotFoundError:
            return ""

    def _await_socket(self, socket: Path, timeout_s: float) -> None:
        deadline = time.monotonic() + timeout_s
        while not socket.is_socket():
            if self._serve is None or self._serve.poll() is not None:
                logger.warning("cua-driver stopped as it started. %s", self._tail())
                raise DesktopError("cua-driver stopped as it started.")
            if time.monotonic() > deadline:
                logger.warning("cua-driver socket timeout. %s", self._tail())
                raise DesktopError("cua-driver did not open its socket in time.")
            time.sleep(0.05)

    def _send(self, message: Mapping[str, object]) -> None:
        proxy = self._proxy
        if proxy is None or proxy.stdin is None:
            raise DesktopError("cua-driver's proxy is not running.")
        try:
            proxy.stdin.write(json.dumps(message).encode() + b"\n")
            proxy.stdin.flush()
        except OSError as error:
            logger.warning("cua-driver proxy input closed: %s", error)
            raise DesktopError("cua-driver's proxy closed its input.") from None

    def _request(
        self, method: str, params: Mapping[str, object], timeout_s: float
    ) -> Mapping[str, object]:
        self._next_id += 1
        wanted = self._next_id
        self._send({"jsonrpc": "2.0", "id": wanted, "method": method, "params": dict(params)})
        deadline = time.monotonic() + timeout_s
        while True:
            line = self._read_line(deadline, method)
            try:
                message: object = json.loads(line)
            except json.JSONDecodeError:
                raise DesktopError("cua-driver's proxy wrote a line that is not JSON.") from None
            if isinstance(message, Mapping):
                found = cast(Mapping[str, object], message)
                if found.get("id") == wanted:
                    return found

    def _read_line(self, deadline: float, what: str) -> bytes:
        proxy = self._proxy
        if proxy is None or proxy.stdout is None:
            raise DesktopError("cua-driver's proxy is not running.")
        stream = proxy.stdout
        with selectors.DefaultSelector() as selector:
            selector.register(stream, selectors.EVENT_READ)
            while b"\n" not in self._buffer:
                left = deadline - time.monotonic()
                if left <= 0 or not selector.select(left):
                    raise DesktopError(
                        f"cua-driver did not answer {what} in time; what it did is not known."
                    )
                chunk = os.read(stream.fileno(), 65536)
                if not chunk:
                    raise DesktopError(f"cua-driver's proxy ended while {what} waited.")
                self._buffer += chunk
        line, _, self._buffer = self._buffer.partition(b"\n")
        return line
