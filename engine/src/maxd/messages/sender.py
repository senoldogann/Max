"""Thin AppleScript adapter that sends one iMessage through the Messages app.

The recipient and the text travel as ``osascript`` arguments, never inside
the script source, so nothing the model wrote is ever parsed as
AppleScript. Only the error number of a failure is read back: AppleScript
errors can quote their arguments, so stderr never reaches a result or a
log. Sending to Messages needs the Automation grant for MaxAgent; macOS
asks for it the first time.
"""

import asyncio
import re
import sys
from collections.abc import Sequence
from typing import Protocol

from maxd.messages.logic import Recipient

#: How long one send may take, a first Automation prompt included.
SEND_TIMEOUT_SECONDS = 60.0

_SCRIPT = """\
on run argv
    set targetKind to item 1 of argv
    set targetValue to item 2 of argv
    set messageText to item 3 of argv
    tell application "Messages"
        if targetKind is "chat" then
            send messageText to chat id targetValue
        else
            set chosenService to 1st account whose service type = iMessage
            send messageText to participant targetValue of chosenService
        end if
    end tell
end run
"""

#: AppleScript error numbers the owner can act on.
_NOT_PERMITTED = (-1743, -1744)
_NOT_FOUND = (-1728, -1719)


class SendError(RuntimeError):
    """Messages did not take the message; the text says what to do."""


class DeliveryUnknown(RuntimeError):
    """The adapter lost confirmation, not necessarily the send."""


class MessageSender(Protocol):
    async def send(self, recipient: Recipient, text: str) -> None: ...


def osascript_arguments(recipient: Recipient, text: str) -> tuple[str, ...]:
    """The ``osascript`` argv: the fixed script, then the values as plain arguments."""
    return ("/usr/bin/osascript", "-e", _SCRIPT, recipient.kind, recipient.value, text)


def error_number(stderr: bytes) -> int | None:
    """The trailing ``(-1743)`` of an osascript error, and nothing else from it."""
    found = re.search(rb"\((-?\d{1,6})\)\s*$", stderr.strip())
    return int(found.group(1)) if found else None


def send_failure(number: int | None) -> str:
    """The model-facing message for a failed send, by error number only."""
    if number in _NOT_PERMITTED:
        return (
            "Messages refused Max: allow MaxAgent to control Messages in "
            "System Settings → Privacy & Security → Automation, then try again."
        )
    if number in _NOT_FOUND:
        return "Messages could not find that recipient or chat; check the number or chat id."
    suffix = f" (AppleScript error {number})" if number is not None else ""
    return f"Messages did not send the message{suffix}."


class AppleScriptSender:
    """Sends through ``osascript``; the child is killed on timeout or cancel."""

    def __init__(self, timeout: float = SEND_TIMEOUT_SECONDS) -> None:
        self._timeout = timeout

    async def send(self, recipient: Recipient, text: str) -> None:
        if sys.platform != "darwin":
            raise SendError("Sending iMessages is only available on macOS.")
        await _run(osascript_arguments(recipient, text), self._timeout)


async def _run(argv: Sequence[str], timeout: float) -> None:
    child = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(child.communicate(), timeout)
    except BaseException:
        if child.returncode is None:
            child.kill()
            await child.wait()
        raise
    if child.returncode != 0:
        number = error_number(stderr)
        if number not in (*_NOT_PERMITTED, *_NOT_FOUND):
            raise DeliveryUnknown("Check Messages before sending again; delivery is uncertain.")
        raise SendError(send_failure(number))
