"""A command's output: the head and the tail of the stream, rendered for the model.

Ported from Dot's ``OutputWindow`` (``tools/shell.py``, commit f220a1e). A
command can print gigabytes; the window keeps the first 64 KiB and the last
192 KiB, with a marker naming what was left out. The rendered text is masked
against known secrets and fenced as untrusted data: a command can print a
file or a page someone else wrote.
"""

from collections import deque
from secrets import token_hex

from maxd.browser.snapshot.text import fence_untrusted
from maxd.hands.env_filter import mask_secrets

HEAD_BYTES = 64 * 1024
TAIL_BYTES = 192 * 1024


class OutputWindow:
    """Keeps the first and last bytes of a stream, so a huge output stays bounded."""

    def __init__(self) -> None:
        self._head = bytearray()
        self._tail: deque[bytes] = deque()
        self._tail_size = 0
        self.dropped = 0

    def feed(self, chunk: bytes) -> None:
        room = HEAD_BYTES - len(self._head)
        if room > 0:
            self._head.extend(chunk[:room])
            chunk = chunk[room:]
        if not chunk:
            return
        self._tail.append(chunk)
        self._tail_size += len(chunk)
        while self._tail_size > TAIL_BYTES:
            removed = self._tail.popleft()
            excess = self._tail_size - TAIL_BYTES
            if len(removed) > excess:
                # Keep the part of the oldest chunk that still fits.
                self._tail.appendleft(removed[excess:])
                self._tail_size -= excess
                self.dropped += excess
                return
            self._tail_size -= len(removed)
            self.dropped += len(removed)

    def render(self) -> str:
        head = self._head.decode("utf-8", errors="replace")
        tail = b"".join(self._tail).decode("utf-8", errors="replace")
        if self.dropped:
            return f"{head}\n[... {self.dropped} bytes omitted ...]\n{tail}"
        return head + tail


def shell_result(header: str, output: str, secrets: frozenset[str]) -> str:
    """The header line, then the output masked and fenced as untrusted data."""
    body = mask_secrets(output.strip(), secrets)
    if not body:
        return header
    return f"{header}\n{fence_untrusted('shell', body, token_hex(8))}"


def exit_header(code: int | None, seconds: float, timed_out: bool, limit: float) -> str:
    """How a command ended, in one line the model reads first."""
    if timed_out:
        return f"[timed out after {limit:.0f}s; the process group was killed]"
    if code is None or code < 0:
        return f"[killed after {seconds:.1f}s]"
    return f"[exit {code} in {seconds:.1f}s]"
