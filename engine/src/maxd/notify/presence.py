"""Which of the owner's clients are in the foreground right now (task 884).

A client reports foreground/background on the live socket, and again
while it stays in the foreground; a report expires
``PRESENCE_EXPIRY_SECONDS`` after it arrives, so a client that dies,
loses its socket or is suspended without a background report stops
counting on its own. A client that never reports (an old app) never
counts, which keeps today's push behaviour for it.

The push notifier reads ``any_foreground`` at send time: while any
client is in the foreground, a push that does not need the owner's
answer goes to no device, because the owner is already looking at
Max somewhere.
"""

import time
from collections.abc import Callable

#: How long one foreground report counts without a newer one.
PRESENCE_EXPIRY_SECONDS = 90.0


class ClientPresence:
    """The last foreground report of each device, with its expiry."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        #: Device id to the monotonic time its foreground report expires.
        self._foreground_until: dict[int, float] = {}

    def report(self, device_id: int, foreground: bool) -> None:
        """Record one client's report; background clears it at once."""
        if foreground:
            self._foreground_until[device_id] = self._clock() + PRESENCE_EXPIRY_SECONDS
        else:
            self._foreground_until.pop(device_id, None)

    def any_foreground(self) -> bool:
        """Whether any client's foreground report is still fresh."""
        now = self._clock()
        expired = [device for device, until in self._foreground_until.items() if until <= now]
        for device in expired:
            del self._foreground_until[device]
        return bool(self._foreground_until)
