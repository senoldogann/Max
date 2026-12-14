"""Bounded, fenced shell output (task 321).

``OutputWindow`` is ported from Dot (github.com/senoldogann/Dot at
f220a1e, ``tools/shell.py``): output keeps its head and its tail
(64 KiB + 192 KiB) with an omitted marker, so a huge output stays
bounded yet shows how it started and how it ended. The fence marks the
output as untrusted data for the model, with a nonce only the real
closing tag carries.
"""

import re
from collections import deque
from secrets import token_hex

_HEAD_BYTES = 64 * 1024
_TAIL_BYTES = 192 * 1024


class OutputWindow:
    """Keeps the first and last bytes of a stream."""

    def __init__(self) -> None:
        self._head = bytearray()
        self._tail: deque[bytes] = deque()
        self._tail_size = 0
        self.dropped = 0

    def feed(self, chunk: bytes) -> None:
        room = _HEAD_BYTES - len(self._head)
        if room > 0:
            self._head.extend(chunk[:room])
            chunk = chunk[room:]
        if not chunk:
            return
        if len(chunk) > _TAIL_BYTES:
            self.dropped += len(chunk) - _TAIL_BYTES
            chunk = chunk[-_TAIL_BYTES:]
        self._tail.append(chunk)
        self._tail_size += len(chunk)
        while self._tail_size > _TAIL_BYTES:
            excess = self._tail_size - _TAIL_BYTES
            first = self._tail[0]
            if len(first) <= excess:
                self._tail.popleft()
                self._tail_size -= len(first)
                self.dropped += len(first)
            else:
                self._tail[0] = first[excess:]
                self._tail_size -= excess
                self.dropped += excess

    def render(self) -> str:
        head = self._head.decode("utf-8", errors="replace")
        tail = b"".join(self._tail).decode("utf-8", errors="replace")
        if self.dropped:
            return f"{head}\n[... {self.dropped} bytes omitted ...]\n{tail}"
        return head + tail


def fenced_output(body: str) -> str:
    """Command output inside its untrusted fence (the calendar fence's
    shape): every closing tag in the body is broken, so only the
    fence's own nonce tag ends it."""
    nonce = token_hex(8)
    safe = re.sub(r"</(?=shell_output)", r"<\\/", body, flags=re.IGNORECASE)
    return f'<shell_output nonce="{nonce}">\n{safe}\n</shell_output nonce="{nonce}">'
