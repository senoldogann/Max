"""Bounded inert text from a terminal; no display commands or raw-byte publication."""

import codecs
import re
from enum import Enum, auto

from maxd.shell.output import OutputWindow, fenced_output
from maxd.shell.pty_channel import MAX_PTY_TRANSFER

_MAX_SECRETS = 64
_MAX_SECRET_WIDTH = 4096
_MAX_SECRET_TOTAL = 16 * 1024


class _Mode(Enum):
    TEXT = auto()
    ESC = auto()
    ESC_INTERMEDIATE = auto()
    CSI = auto()
    STRING = auto()
    STRING_ESC = auto()


class _PlainText:
    """Discard terminal control sequences even when the stream splits them."""

    def __init__(self) -> None:
        self._mode = _Mode.TEXT

    def feed(self, text: str) -> str:
        result: list[str] = []
        for char in text:
            self._take(char, result)
        return "".join(result)

    def _take(self, char: str, out: list[str]) -> None:
        match self._mode:
            case _Mode.TEXT:
                if char == "\x1b":
                    self._mode = _Mode.ESC
                elif char == "\x9b":
                    self._mode = _Mode.CSI
                elif char in "\x90\x98\x9d\x9e\x9f":
                    self._mode = _Mode.STRING
                elif char.isprintable() or char in "\n\t":
                    out.append(char)
            case _Mode.ESC:
                if char == "[":
                    self._mode = _Mode.CSI
                elif char in "]PX^_":
                    self._mode = _Mode.STRING
                elif " " <= char <= "/":
                    self._mode = _Mode.ESC_INTERMEDIATE
                elif char != "\x1b":
                    self._mode = _Mode.TEXT
            case _Mode.ESC_INTERMEDIATE:
                if char == "\x1b":
                    self._mode = _Mode.ESC
                elif "0" <= char <= "~":
                    self._mode = _Mode.TEXT
            case _Mode.CSI:
                if char == "\x1b":
                    self._mode = _Mode.ESC
                elif "@" <= char <= "~":
                    self._mode = _Mode.TEXT
            case _Mode.STRING:
                if char in "\a\x9c":
                    self._mode = _Mode.TEXT
                elif char == "\x1b":
                    self._mode = _Mode.STRING_ESC
            case _Mode.STRING_ESC:
                if char in "\\\a\x9c":
                    self._mode = _Mode.TEXT
                elif char != "\x1b":
                    self._mode = _Mode.STRING


class PtyOutput:
    """Decode and mask one bounded stream before keeping its retained window.

    Known secret values must be printable and fit the explicit limits; the
    caller gets no output if that precondition cannot be met. No credentials
    are discovered here, and the result does not promise unknown data is safe.
    """

    def __init__(self, secrets: tuple[str, ...]) -> None:
        if (
            len(secrets) > _MAX_SECRETS
            or sum(map(len, secrets)) > _MAX_SECRET_TOTAL
            or any(not value.isprintable() or len(value) > _MAX_SECRET_WIDTH for value in secrets)
        ):
            raise ValueError("Terminal output masking inputs are invalid or exceed their limits.")
        ordered = sorted(set(secrets), key=len, reverse=True)
        self._pattern = re.compile("|".join(map(re.escape, ordered))) if ordered else None
        self._overlap = len(ordered[0]) - 1 if ordered else 0
        self._held = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._plain = _PlainText()
        self._window = OutputWindow()
        self._finished = False

    def feed(self, chunk: bytes) -> None:
        if self._finished or len(chunk) > MAX_PTY_TRANSFER:
            raise ValueError("Terminal output is finished or the chunk exceeds its limit.")
        self._store(self._plain.feed(self._decoder.decode(chunk)), final=False)

    def finish(self) -> None:
        if not self._finished:
            self._finished = True
            self._store(self._plain.feed(self._decoder.decode(b"", final=True)), final=True)

    def _store(self, text: str, *, final: bool) -> None:
        buffer = self._held + text
        if self._pattern is None:
            self._window.feed(buffer.encode())
            return
        # The withheld suffix could still become a secret on the next read.
        # An already complete match may consume bytes into that suffix.
        cutoff = len(buffer) if final else max(0, len(buffer) - self._overlap)
        cursor = 0
        parts: list[str] = []
        for match in self._pattern.finditer(buffer):
            if match.start() >= cutoff:
                break
            parts.extend((buffer[cursor : match.start()], "[secret hidden]"))
            cursor = match.end()
        end = max(cursor, cutoff)
        parts.append(buffer[cursor:end])
        self._held = buffer[end:]
        self._window.feed("".join(parts).encode())

    def fenced(self) -> str:
        """A snapshot of fully processed, explicitly untrusted text."""
        return fenced_output(self._window.render())
