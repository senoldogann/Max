"""The cua-driver child process and its MCP proxy wire (task 609).

Split from :mod:`maxd.desktop.cua`, which holds the pure builders,
parsers and the check of the binary on disk.
"""

import contextlib
import json
import os
import selectors
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping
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
    session_ended,
)
from maxd.desktop.service import DesktopError

_PROTOCOL = "2025-06-18"
_SOCKET_ROOT = "/tmp"  # a Unix socket path must fit in sun_path
_TAIL = 2000


class CuaDriver:
    """A cua-driver daemon of Max's own and its MCP proxy; one call at a time.

    A call that fails on the way closes both: what it did is not known,
    and it is never sent again. A refusal before sending anything raises
    :class:`DriverRefused` and leaves the driver usable.
    """

    def __init__(
        self,
        binary: Path,
        start_timeout_s: float = START_TIMEOUT_S,
        call_timeout_s: float = CALL_TIMEOUT_S,
    ) -> None:
        self._call_timeout_s = call_timeout_s
        self._lock = threading.Lock()
        self._next_id = 0
        self._buffer = b""
        self._closed = False
        self._folder = Path(tempfile.mkdtemp(prefix="maxcua.", dir=_SOCKET_ROOT))
        socket = self._folder / "s"
        env = child_env()
        self._serve_log = self._folder / "serve.log"
        self._proxy: subprocess.Popen[bytes] | None = None
        try:
            with self._serve_log.open("wb") as log:
                self._serve = subprocess.Popen(
                    [str(binary), "serve", "--embedded", "--no-overlay",
                     "--socket", str(socket)],
                    stdin=subprocess.DEVNULL, stdout=log,
                    stderr=subprocess.STDOUT, env=env,
                )  # fmt: skip
            self._await_socket(socket, start_timeout_s)
            self._proxy = subprocess.Popen(
                [str(binary), "mcp", "--embedded", "--socket", str(socket)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, env=env,
            )  # fmt: skip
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
            self.close()
            raise DesktopError(f"cua-driver could not start: {error}") from None
        except BaseException:
            self.close()
            raise

    @property
    def alive(self) -> bool:
        return (
            not self._closed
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
                self.close()
                raise DesktopError(
                    f"cua-driver ended Max's session and did not start it again; "
                    f"nothing of {tool} was sent."
                )
            result = self._call_once(tool, arguments)
        if result.is_error and result.effect == "refused":
            raise DriverRefused(
                f"cua-driver refused {tool} before sending it: {result.text}",
                result.code or "refused",
            )
        if result.is_error:
            self.close()
            raise DesktopError(f"cua-driver could not do {tool}: {result.text}")
        return result

    def _call_once(self, tool: str, arguments: Arguments) -> CuaResult:
        with self._lock:
            if not self.alive:
                raise DesktopError("cua-driver is not running; nothing was sent.")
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

    def close(self) -> None:
        self._closed = True
        for process in (self._proxy, getattr(self, "_serve", None)):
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
            if self._serve.poll() is not None:
                raise DesktopError(f"cua-driver stopped as it started. {self._tail()}")
            if time.monotonic() > deadline:
                raise DesktopError(f"cua-driver did not open its socket in time. {self._tail()}")
            time.sleep(0.05)

    def _send(self, message: Mapping[str, object]) -> None:
        proxy = self._proxy
        if proxy is None or proxy.stdin is None:
            raise DesktopError("cua-driver's proxy is not running.")
        try:
            proxy.stdin.write(json.dumps(message).encode() + b"\n")
            proxy.stdin.flush()
        except OSError as error:
            raise DesktopError(f"cua-driver's proxy closed its input: {error}") from None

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
