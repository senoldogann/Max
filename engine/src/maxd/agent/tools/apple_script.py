"""``apple_script``: AppleScript and JXA through ``/usr/bin/osascript`` (task 324).

Ported from Dot (github.com/senoldogann/Dot at f220a1e,
``src/dotagent/tools/apple.py`` and ``src/dotagent/desktop/script.py``)
and adapted to Max's gate: a script is arbitrary code that can also
send and delete, so the call falls under ``run_commands`` (primary),
``send`` and ``delete`` together (task 320) and a tainted conversation
asks even in Full Auto (task 319). The script text itself is what the
owner approves, so the card shows it whole, like a shell command.

The result is another app's text, so it taints the conversation. The
tool is classified conditional in :mod:`maxd.agent.taint` and marks
through the untrusted hook after the gate allows and before osascript
starts: the gate reads the taint the conversation already had, not
this call's own mark (the registry wrapper marks before the handler,
which would make every call ask), and no result can enter unmarked.
If the mark cannot be stored the script does not run.

osascript runs directly, never through a shell, with the script as
one ``-e`` argument the way Dot ran it: no interpolation, and the
length cap keeps it far under the argument limit. It runs in its own
session so a timeout or a stopped run kills the whole group, and its
environment is the shell tools' filtered one. That filtering is
hygiene, not a boundary: the script is not sandboxed, runs as the
owner, and can read the disk or other processes' arguments, so it can
reach anything the owner can; the gate and the card are the boundary.
Unlike the shell it is not disclaimed either: driving other apps is
the point, so it holds MaxAgent's Automation grants (hands.md).
"""

import asyncio
import contextlib
import os
import re
import signal
from collections.abc import Mapping
from dataclasses import dataclass
from secrets import token_hex
from typing import Literal, Protocol

TOOL_NAME = "apple_script"
OSASCRIPT_PATH = "/usr/bin/osascript"
#: The longest script the approval card can show whole, chunked across
#: its rows. A longer script belongs in a file; this tool does not run
#: files, so split the work into calls the owner can read.
MAX_SCRIPT_CHARS = 4000
#: A script runs at most this long, synchronously (task 324). A script
#: that needs longer is split, or waits on an Automation dialog.
TIMEOUT_SECONDS = 30.0
#: The result text the model reads, fence included, stays within this.
MAX_RESULT_BYTES = 16 * 1024

type ScriptLanguage = Literal["AppleScript", "JavaScript"]

#: What an osascript error number means and the move that helps next,
#: from Dot's ``desktop/script.py`` (f220a1e): macOS writes the message
#: in the owner's language but the number is the same everywhere.
_ERROR_NUMBER = re.compile(r"\((-?\d{1,6})\)\s*$")
_ERROR_MEANINGS: dict[int, str] = {
    -128: "the user cancelled a dialog the script showed",
    -600: "the application is not running: activate it first, or open it with desktop_act",
    -609: "the connection to the application broke: it quit or crashed while the script ran",
    -1708: "the application does not understand that command: check its scripting dictionary",
    -1712: "the application did not answer in time: it may be busy or showing a dialog",
    -1728: "the object the script named does not exist: read what exists first",
    -1743: "macOS did not allow Apple events to that application: the owner must allow Max "
    "under System Settings > Privacy & Security > Automation; do not retry until then",
    -2700: "the script raised an error of its own; its message says why",
    -2741: "the script does not compile: fix its syntax",
    -10004: "a privilege violation: the application refused the command",
    -25211: "assistive access is not allowed for System Events UI scripting: the owner must "
    "allow Max under System Settings > Privacy & Security > Accessibility",
}


@dataclass(frozen=True, slots=True)
class ScriptOutcome:
    """One finished osascript run; ``timed_out`` means it was killed."""

    exit_code: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    #: Bytes the script printed past what was kept, stdout and stderr.
    dropped_bytes: int = 0


class ScriptRunner(Protocol):
    async def __call__(
        self, language: ScriptLanguage, script: str, env: Mapping[str, str], timeout_s: float
    ) -> ScriptOutcome: ...


async def _read_capped(stream: asyncio.StreamReader, cap: int) -> tuple[bytes, int]:
    """The first ``cap`` bytes of ``stream`` and how many more it held.

    The rest is drained and dropped, so a script printing without end
    neither fills memory nor blocks on a full pipe before the timeout.
    """
    kept = bytearray()
    dropped = 0
    while chunk := await stream.read(65536):
        room = cap - len(kept)
        kept += chunk[:room] if room > 0 else b""
        dropped += max(0, len(chunk) - max(room, 0))
    return bytes(kept), dropped


def _kill_group(process: asyncio.subprocess.Process) -> None:
    """Kill osascript and everything it started (Dot, item 1299): a
    ``do shell script`` child would otherwise outlive its run."""
    if process.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)


async def run_osascript(
    language: ScriptLanguage,
    script: str,
    env: Mapping[str, str],
    timeout_s: float,
    osascript: str = OSASCRIPT_PATH,
) -> ScriptOutcome:
    """Run one script through osascript, killed whole at ``timeout_s``.

    A cancelled wait kills the group too, so a stopped run's script
    never goes on acting on the Mac without it.
    """
    process = await asyncio.create_subprocess_exec(
        osascript,
        "-l",
        language,
        "-e",
        script,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=dict(env),
        start_new_session=True,
    )
    stdout_stream, stderr_stream = process.stdout, process.stderr
    assert stdout_stream is not None and stderr_stream is not None

    async def collect() -> tuple[tuple[bytes, int], tuple[bytes, int]]:
        # The timeout bounds the readers and the wait together: a
        # script that closes its pipes and keeps running (or an app
        # holding it) must not outlive the limit (review, task 324).
        drained = await asyncio.gather(
            _read_capped(stdout_stream, MAX_RESULT_BYTES),
            _read_capped(stderr_stream, MAX_RESULT_BYTES),
        )
        await process.wait()
        return drained[0], drained[1]

    try:
        (stdout, out_dropped), (stderr, err_dropped) = await asyncio.wait_for(collect(), timeout_s)
    except TimeoutError:
        _kill_group(process)
        await process.wait()
        return ScriptOutcome(None, b"", b"", timed_out=True)
    except asyncio.CancelledError:
        _kill_group(process)
        raise
    finally:
        _kill_group(process)
    return ScriptOutcome(
        process.returncode, stdout, stderr, dropped_bytes=out_dropped + err_dropped
    )


def _fenced(body: str, limit: int = MAX_RESULT_BYTES) -> str:
    """``body`` inside the script fence, fitted to the byte budget: only
    the fence's own nonce tag ends it, whatever the app returned."""
    nonce = token_hex(8)
    opening = f'<script_output nonce="{nonce}">\n'
    closing = f'\n</script_output nonce="{nonce}">'
    safe = re.sub(r"</(?=script_output)", r"<\\/", body, flags=re.IGNORECASE)
    room = limit - len(opening.encode()) - len(closing.encode())
    encoded = safe.encode()
    if len(encoded) > room:
        marker = "\n[result cut at 16 KB]"
        safe = encoded[: room - len(marker.encode())].decode("utf-8", "ignore") + marker
    return opening + safe + closing


def error_text(outcome: ScriptOutcome) -> str:
    said = outcome.stderr.decode("utf-8", "replace").strip()
    found = _ERROR_NUMBER.search(said)
    number = int(found.group(1)) if found else None
    meaning = _ERROR_MEANINGS.get(number) if number is not None else None
    head = (
        f"osascript failed with error {number}: {meaning}"
        if meaning
        else f"osascript failed (exit {outcome.exit_code})"
    )
    if not said:
        return head
    # The cap covers the whole error text, head included (review).
    return f"{head}\n{_fenced(said, MAX_RESULT_BYTES - len(head.encode()) - 1)}"
