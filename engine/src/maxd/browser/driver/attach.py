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
(``redact_endpoint`` removes it from driver messages). Before the path is
sent anywhere, the endpoint's identity is verified (task 554): the lock's
pid must be a Chrome process for this data directory, and the listener
must answer ``GET /json/version`` as that same Chrome. A stale lock whose
pid was reused, plus a reused port, must never receive the path.
"""

import http.client
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from maxd.browser.driver.types import BrowserDriverError
from maxd.browser.modes import default_owner_chrome_dir

INSPECT_PAGE = "chrome://inspect/#remote-debugging"
CHROME_NOT_RUNNING = "Chrome is not running; open Chrome and try again"

_PORT_FILE = "DevToolsActivePort"
_SINGLETON_LOCK = "SingletonLock"
_BROWSER_PATH_PREFIX = "/devtools/browser/"
_LOOPBACK = "127.0.0.1"
_MAX_PORT = 65_535
_SHOWN_CHARS = 20
_CONNECT_TIMEOUT_S = 2.0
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


def _process_command(pid: int) -> str | None:
    """The command line of ``pid``, or ``None`` when it cannot be read.

    ``/proc`` on Linux (tests), ``ps`` on macOS, where the owner's Chrome
    runs. The command is only ever compared, never logged: it can carry
    the owner's paths.
    """
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        raw = b""
    if raw:
        return raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()
    try:
        done = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=_CONNECT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    command = done.stdout.strip()
    return command or None


def is_chrome_for(command: str | None, data_dir: Path) -> bool:
    """Whether ``command`` is the main Chrome process for ``data_dir``.

    The executable must be Chrome or Chromium (never a ``--type=`` helper),
    and its ``--user-data-dir`` must name ``data_dir``. A Chrome the owner
    opened from Finder carries no such switch, so no switch counts only
    for the default data directory. ``ps`` prints paths unquoted, so the
    executable is everything before the first switch and the data
    directory value runs to the next switch.
    """
    if not command or " --type=" in command:
        return False
    executable = command.split(" --", 1)[0].strip()
    name = executable.rsplit("/", 1)[-1].lower()
    if "chrome" not in name and "chromium" not in name:
        return False
    match = re.search(r"--user-data-dir=(.+?)(?=\s--|\s*$)", command)
    if match is None:
        return data_dir == default_owner_chrome_dir(Path.home())
    return Path(match.group(1).strip()).expanduser() == data_dir.expanduser()


def _holder_is_chrome(data_dir: Path) -> bool:
    """Whether the lock's pid is a Chrome process for ``data_dir``."""
    pid = profile_holder_pid(data_dir)
    return pid is not None and is_chrome_for(_process_command(pid), data_dir)


def _version_matches(endpoint: DebugEndpoint) -> bool:
    """Whether the listener answers ``/json/version`` as this endpoint's Chrome.

    The one request sent before the secret path is used names no secret:
    Chrome answers with its version and the ``webSocketDebuggerUrl`` of
    the browser, whose host, port and path must be this endpoint's. A
    listener that is not Chrome, or a Chrome on another data directory
    whose port was reused, fails here and never sees the path.
    """
    connection = http.client.HTTPConnection(_LOOPBACK, endpoint.port, timeout=_CONNECT_TIMEOUT_S)
    try:
        connection.request("GET", "/json/version")
        response = connection.getresponse()
        body = response.read(65_536)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()
    if response.status != 200:
        return False
    try:
        parsed: object = json.loads(body)
    except ValueError:
        return False
    if not isinstance(parsed, dict):
        return False
    version = cast(dict[str, object], parsed)
    browser = version.get("Browser")
    socket_url = version.get("webSocketDebuggerUrl")
    if not isinstance(browser, str) or not isinstance(socket_url, str):
        return False
    if not browser.startswith(("Chrome/", "Chromium/", "HeadlessChrome/")):
        return False
    parts = urlsplit(socket_url)
    return (
        parts.scheme == "ws"
        and parts.hostname in (_LOOPBACK, "localhost")
        and parts.port == endpoint.port
        and parts.path == endpoint.path
    )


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
    if not _holder_is_chrome(data_dir):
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
    endpoint = parse_port_file(text, port_file)
    if not _version_matches(endpoint):
        return ChromeState(running=True, remote_debugging=False, port=None)
    return ChromeState(running=True, remote_debugging=True, port=endpoint.port)


def read_debug_endpoint(data_dir: Path) -> DebugEndpoint:
    """Where the Chrome on ``data_dir`` listens; raises with what to do."""
    if not _holder_is_chrome(data_dir):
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
    if not _version_matches(endpoint):
        raise AttachError(_NOT_ALLOWED)
    return endpoint
