"""Run AppleScript or JavaScript for Automation through ``/usr/bin/osascript``.

The rules (what a script may contain, the environment it gets, how its
output is cut and how a failure reads) are pure functions; ``Osascript``
is the thin adapter that spawns the process. The script goes in on stdin,
so its text never appears in a process listing. Every ``MAX_*`` variable
is dropped from the environment: the daemon's own settings and tokens are
no business of a script's ``do shell script``.

osascript runs under MaxAgent, so macOS asks the owner once per target app
for Automation (System Settings > Privacy & Security > Automation). Until
the owner answers, osascript waits; the timeout ends it.
"""

import asyncio
import os
import signal
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from maxd.approvals.presentation import SCRIPT_ROW_LIMIT
from maxd.hidden_text import is_hidden_character

type ScriptLanguage = Literal["AppleScript", "JavaScript"]

OSASCRIPT = "/usr/bin/osascript"
#: How long one script may run before it is killed.
TIMEOUT_SECONDS = 30.0
#: The most output, in UTF-8 bytes, that goes back to the model.
MAX_OUTPUT_BYTES = 16 * 1024
#: The longest script accepted: the approval card shows every character
#: (``maxd.approvals.presentation.SCRIPT_ROW_LIMIT``).
MAX_SCRIPT_CHARS = SCRIPT_ROW_LIMIT
#: The prefix of the daemon's own environment variables.
_MAX_PREFIX = "MAX_"
#: AppleScript's "not authorized to send Apple events" error number.
_NOT_AUTHORIZED = "-1743"
#: The most stderr an error message quotes.
_MAX_ERROR_CHARS = 600


@dataclass(frozen=True, slots=True)
class ScriptRun:
    """What one osascript run gave back. ``returncode`` is None on a timeout."""

    returncode: int | None
    stdout: bytes
    stderr: bytes


def script_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """``environ`` without any ``MAX_*`` variable."""
    return {name: value for name, value in environ.items() if not name.startswith(_MAX_PREFIX)}


def script_problem(script: str) -> str | None:
    """Why ``script`` cannot run, or None.

    The owner approves the script on a card, so the card must show all of
    it: no character the card would hide or drop (control and format
    characters other than newline and tab, default-ignorable ones), and no
    more than :data:`MAX_SCRIPT_CHARS`.
    """
    if not script.strip():
        return "The script is empty."
    if len(script) > MAX_SCRIPT_CHARS:
        return f"The script is longer than {MAX_SCRIPT_CHARS} characters; split it."
    for char in script:
        hidden = is_hidden_character(char)
        control = unicodedata.category(char)[0] == "C" and char not in "\n\t"
        if hidden or control:
            return (
                f"The script holds a hidden or control character (U+{ord(char):04X}); "
                "write it in plain text with newlines and tabs only."
            )
    return None


def capped_output(data: bytes, limit: int) -> tuple[str, bool]:
    """``data`` as text, cut to at most ``limit`` UTF-8 bytes on a character
    boundary, and whether it was cut. Bytes that are not UTF-8 read as U+FFFD."""
    text = data.decode("utf-8", errors="replace")
    encoded = text.encode("utf-8")
    if len(encoded) <= limit:
        return text, False
    return encoded[:limit].decode("utf-8", errors="ignore"), True


def failure_message(run: ScriptRun, timeout_seconds: float) -> str:
    """What the model reads when a script did not succeed."""
    if run.returncode is None:
        return (
            f"The script did not finish within {timeout_seconds:g} s and was stopped. "
            "If it was the first script for that app, macOS may be waiting for the owner to "
            "allow Automation at the Mac; otherwise the app may still be busy, so check before "
            "running it again."
        )
    detail, _ = capped_output(run.stderr, _MAX_ERROR_CHARS)
    detail = detail.strip()
    if _NOT_AUTHORIZED in detail:
        return (
            "macOS has not allowed Max to control that app. The owner must allow Max in "
            "System Settings > Privacy & Security > Automation, once, at the Mac. "
            f"osascript said: {detail}"
        )
    return f"The script failed (exit {run.returncode}). osascript said: {detail or '(nothing)'}"


class Osascript:
    """The adapter: one ``osascript`` process per script."""

    async def run(self, language: ScriptLanguage, script: str, timeout_seconds: float) -> ScriptRun:
        process = await asyncio.create_subprocess_exec(
            OSASCRIPT,
            "-l",
            language,
            "-",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=script_environment(os.environ),
            start_new_session=True,
        )
        try:
            async with asyncio.timeout(timeout_seconds):
                stdout, stderr = await process.communicate(script.encode("utf-8"))
        except TimeoutError:
            _kill_group(process.pid)
            _ = await process.wait()
            return ScriptRun(None, b"", b"")
        except asyncio.CancelledError:
            _kill_group(process.pid)
            raise
        return ScriptRun(process.returncode, stdout, stderr)


def _kill_group(pid: int) -> None:
    """Kill the script's whole session; it may already be gone."""
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
