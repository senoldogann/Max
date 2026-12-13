"""Run AppleScript or JavaScript for Automation through ``/usr/bin/osascript``.

The rules (what a script may contain, the environment it gets, how its
output is cut and how a failure reads) are pure functions; ``Osascript``
is the thin adapter that spawns the process. The script goes in on stdin,
so its text never appears in a process listing. The environment is built
from a short allowlist (:data:`SCRIPT_ENV_NAMES`, ``LC_*``): the daemon's
own settings, provider keys and tokens are no business of a script's
``do shell script``.

osascript runs under MaxAgent, so macOS asks the owner once per target app
for Automation (System Settings > Privacy & Security > Automation). Until
the owner answers, osascript waits; the timeout ends it.
"""

import asyncio
import os
import re
import signal
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from maxd.hidden_text import is_hidden_character
from maxd.script_limits import SCRIPT_ROW_LIMIT

type ScriptLanguage = Literal["AppleScript", "JavaScript"]

OSASCRIPT = "/usr/bin/osascript"
#: How long one script may run before it is killed.
TIMEOUT_SECONDS = 30.0
#: The most output, in UTF-8 bytes, that goes back to the model.
MAX_OUTPUT_BYTES = 16 * 1024
#: The longest script accepted: the approval card shows every character
#: (``maxd.script_limits.SCRIPT_ROW_LIMIT``).
MAX_SCRIPT_CHARS = SCRIPT_ROW_LIMIT
#: The only variables a script gets, besides the ``LC_*`` locale ones.
SCRIPT_ENV_NAMES = frozenset({"PATH", "HOME", "LANG", "TMPDIR", "USER", "SHELL"})
_LOCALE_PREFIX = "LC_"
#: ``do shell script`` (AppleScript) or ``doShellScript`` (JXA), any case.
_SHELL_ESCAPE = re.compile(r"do\s*shell\s*script", re.IGNORECASE)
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
    """The allowlisted part of ``environ``: :data:`SCRIPT_ENV_NAMES` and
    ``LC_*``. Everything else (``MAX_*``, ``ANTHROPIC_*``, ``CLAUDE_CODE_*``,
    any other key or token the daemon holds) stays out."""
    return {
        name: value
        for name, value in environ.items()
        if name in SCRIPT_ENV_NAMES or name.startswith(_LOCALE_PREFIX)
    }


def runs_shell(script: str) -> bool:
    """Whether ``script`` names ``do shell script`` or JXA's ``doShellScript``.

    Such a script runs commands outside the sandbox the shell tool will
    have (task 321), so it asks the owner in every approval mode until
    that sandbox is on main. A string match is bypassable (``run script``
    of a built string); it raises the bar, the taint rule still holds.
    """
    return _SHELL_ESCAPE.search(script) is not None


def script_problem(script: str) -> str | None:
    """Why ``script`` cannot run, or None.

    The owner approves the script on a card, so the card must show all of
    it: no character the card would hide or drop (control and format
    characters other than newline and tab, default-ignorable ones, the
    line and paragraph separators JXA reads as line breaks), and no more
    than :data:`MAX_SCRIPT_CHARS`.
    """
    if not script.strip():
        return "The script is empty."
    if len(script) > MAX_SCRIPT_CHARS:
        return f"The script is longer than {MAX_SCRIPT_CHARS} characters; split it."
    for char in script:
        hidden = is_hidden_character(char)
        category = unicodedata.category(char)
        control = category[0] == "C" and char not in "\n\t"
        if hidden or control or category in ("Zl", "Zp"):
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


def failure_detail(run: ScriptRun) -> str:
    """osascript's error text, at most :data:`_MAX_ERROR_CHARS` characters.

    It can quote outside content (a mail body in an ``error``), so the
    caller fences it as data before the model reads it.
    """
    detail, _ = capped_output(run.stderr, _MAX_ERROR_CHARS)
    return detail.strip()


def failure_message(run: ScriptRun, timeout_seconds: float, quoted_detail: str) -> str:
    """What the model reads when a script did not succeed. ``quoted_detail``
    is :func:`failure_detail`, already fenced; the guidance stays outside it."""
    if run.returncode is None:
        return (
            f"The script did not finish within {timeout_seconds:g} s and was stopped. "
            "If it was the first script for that app, macOS may be waiting for the owner to "
            "allow Automation at the Mac; otherwise the app may still be busy, so check before "
            "running it again."
        )
    if _NOT_AUTHORIZED in failure_detail(run):
        return (
            "macOS has not allowed Max to control that app. The owner must allow Max in "
            "System Settings > Privacy & Security > Automation, once, at the Mac. "
            f"osascript said:\n{quoted_detail}"
        )
    return f"The script failed (exit {run.returncode}). osascript said:\n{quoted_detail}"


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
