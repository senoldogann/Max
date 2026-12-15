"""The one place a Mail script runs: ``osascript`` as a child process.

The script goes in on stdin, never in argv, so no other process can read
an address, a subject or a draft body off the process list. stdout is
the script's JSON; on failure only the error number is kept from stderr,
because osascript's message can echo Mail's words. Neither stream is
ever logged.
"""

import re
import subprocess
import sys
from typing import Protocol

OSASCRIPT = "/usr/bin/osascript"
_ERROR_NUMBER = re.compile(r"\((-?\d+)\)\s*$")


class ScriptFailed(Exception):
    """The script did not finish; ``number`` is osascript's error number."""

    def __init__(self, number: int | None) -> None:
        super().__init__(number)
        self.number = number


class ScriptRunner(Protocol):
    def run(self, script: str, timeout: float) -> str:
        """The script's stdout; raises ``ScriptFailed`` when it fails."""
        ...


def error_number(stderr: str) -> int | None:
    """The trailing ``(-1743)`` osascript ends an error line with."""
    found = _ERROR_NUMBER.search(stderr.strip())
    return int(found.group(1)) if found else None


class Osascript:
    """Runs JavaScript for Automation through ``/usr/bin/osascript``.

    Blocking: callers run it in a thread under their own deadline, and
    ``timeout`` kills a child that outlives it.
    """

    def run(self, script: str, timeout: float) -> str:
        if sys.platform != "darwin":
            raise ScriptFailed(None)
        try:
            done = subprocess.run(
                [OSASCRIPT, "-l", "JavaScript"],
                input=script,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ScriptFailed(-1712) from None
        except OSError:
            raise ScriptFailed(None) from None
        if done.returncode != 0:
            raise ScriptFailed(error_number(done.stderr))
        return done.stdout
