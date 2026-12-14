"""Finding the Chrome that is already open, so Max works in a tab of it.

Ported from Dot's ``browser/attach.py`` at c72dfdb3e (task 554). Chrome
refuses ``--remote-debugging-port`` on its default data directory (since
version 136). Since version 144 the same thing is a switch the owner flips
at ``chrome://inspect/#remote-debugging`` ("Allow remote debugging for this
browser instance"). With it on, Chrome writes ``DevToolsActivePort`` into
its data directory, the port on the first line and the WebSocket path of
the browser on the second, and it asks the owner to click Allow when a
client connects (the connection waits for the answer). The path is a
capability, since whoever knows it may ask to connect: it is used to build
the endpoint and is never printed, logged or put into an error
(``redact_endpoint`` removes it from driver messages).
"""

import os
import re
import socket
from dataclasses import dataclass, field
from pathlib import Path

from maxd.browser.driver.types import BrowserDriverError

INSPECT_PAGE = "chrome://inspect/#remote-debugging"
CHROME_NOT_RUNNING = "Chrome is not running; open Chrome and try again"

_PORT_FILE = "DevToolsActivePort"
_SINGLETON_LOCK = "SingletonLock"
_BROWSER_PATH_PREFIX = "/devtools/browser/"
_LOOPBACK = "127.0.0.1"
_MAX_PORT = 65_535
_SHOWN_CHARS = 20
_CONNECT_TIMEOUT_S = 0.5
_BROWSER_PATH = re.compile(r"/devtools/browser/[^\s'\"<>]+")
_REDACTED = "/devtools/browser/<redacted>"
_NOT_ALLOWED = (
    f"Chrome does not allow remote debugging; open {INSPECT_PAGE} in Chrome, "
    "switch on 'Allow remote debugging for this browser instance' and try again"
)


class AttachError(BrowserDriverError):
    """The owner's Chrome cannot be attached to; the message says what to do."""

    code = "browser_attach"


@dataclass(frozen=True, slots=True)
class DebugEndpoint:
    """Where the open Chrome listens for a debugger. ``path`` is secret."""

    port: int
    path: str = field(repr=False)


def parse_port_file(text: str, source: Path) -> DebugEndpoint:
    """The endpoint a ``DevToolsActivePort`` file's contents name."""
    lines = text.splitlines()
    if len(lines) < 2:
        raise AttachError(
            f"the DevToolsActivePort file of Chrome is incomplete ({source}, {len(lines)} lines)"
        )
    port_text = lines[0].strip()
    path = lines[1].strip()
    if not (port_text.isascii() and port_text.isdigit() and 0 < int(port_text) <= _MAX_PORT):
        raise AttachError(
            "the DevToolsActivePort file of Chrome names no port "
            f"({source}, first line {port_text[:_SHOWN_CHARS]!r})"
        )
    if not path.startswith(_BROWSER_PATH_PREFIX) or path == _BROWSER_PATH_PREFIX:
        raise AttachError(
            f"the DevToolsActivePort file of Chrome names no browser endpoint ({source})"
        )
    return DebugEndpoint(port=int(port_text), path=path)


def endpoint_url(endpoint: DebugEndpoint) -> str:
    """The WebSocket address a debugger connects to. Never print or log it."""
    return f"ws://{_LOOPBACK}:{endpoint.port}{endpoint.path}"


def redact_endpoint(text: str) -> str:
    """``text`` without any browser WebSocket path in it."""
    return _BROWSER_PATH.sub(_REDACTED, text)


def profile_holder_pid(data_dir: Path) -> int | None:
    """The pid of the Chrome holding ``data_dir``, or ``None`` when none does.

    Chrome points the ``SingletonLock`` symlink at ``<hostname>-<pid>``. A
    lock that cannot be parsed, or whose pid is dead, holds nothing.
    """
    lock = data_dir / _SINGLETON_LOCK
    if not lock.is_symlink():
        return None
    target = os.readlink(lock)
    _, separator, tail = target.rpartition("-")
    pid_text = tail if separator else target
    if not pid_text.isdigit():
        return None
    pid = int(pid_text)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        return pid
    except OverflowError:
        return None
    return pid


def _listening(port: int) -> bool:
    """Whether something answers on the port.

    Chrome never removes its port file, so one is left behind when the
    switch is turned off or Chrome quits; a plain connection tells the two
    apart. Chrome asks the owner only at the WebSocket handshake, never for
    a connection that is closed again at once.
    """
    try:
        with socket.create_connection((_LOOPBACK, port), timeout=_CONNECT_TIMEOUT_S):
            return True
    except OSError:
        return False


@dataclass(frozen=True, slots=True)
class ChromeState:
    """Whether the Chrome on a data directory runs and allows debugging."""

    running: bool
    remote_debugging: bool
    port: int | None


def inspect_chrome(data_dir: Path) -> ChromeState:
    """The state of the Chrome that runs on ``data_dir``.

    A port file left behind by a Chrome that is not running, or that
    stopped listening, counts for nothing.
    """
    if profile_holder_pid(data_dir) is None:
        return ChromeState(running=False, remote_debugging=False, port=None)
    port_file = data_dir / _PORT_FILE
    try:
        text = port_file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ChromeState(running=True, remote_debugging=False, port=None)
    except OSError as error:
        raise AttachError(
            f"the DevToolsActivePort file of Chrome could not be read ({port_file}: {error})"
        ) from error
    port = parse_port_file(text, port_file).port
    if not _listening(port):
        return ChromeState(running=True, remote_debugging=False, port=None)
    return ChromeState(running=True, remote_debugging=True, port=port)


def read_debug_endpoint(data_dir: Path) -> DebugEndpoint:
    """Where the Chrome on ``data_dir`` listens; raises with what to do."""
    holder = profile_holder_pid(data_dir)
    if holder is None:
        raise AttachError(CHROME_NOT_RUNNING)
    port_file = data_dir / _PORT_FILE
    try:
        text = port_file.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise AttachError(_NOT_ALLOWED) from error
    except OSError as error:
        raise AttachError(
            f"the DevToolsActivePort file of Chrome could not be read ({port_file}: {error})"
        ) from error
    endpoint = parse_port_file(text, port_file)
    if not _listening(endpoint.port):
        raise AttachError(_NOT_ALLOWED)
    return endpoint
