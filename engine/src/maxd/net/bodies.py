"""Decoding a fetched body: one coding, never more, and never unbounded.

``httpx`` decodes ``Content-Encoding`` itself, and it decodes every coding it
knows: ``MultiDecoder`` applies a chain, and ``GZipDecoder`` calls
``zlib.decompress`` with no ``max_length``, so a chunk comes back at its whole
size before the caller can look at it. A response labelled ``gzip, gzip`` whose
body is ``gzip(gzip(200 MiB of zeros))`` is 496 bytes on the wire; one
``aiter_bytes`` chunk came back as 209,715,200 bytes, on the event loop, where
the call's deadline could not stop it.

So the fetch asks for gzip or deflate only, reads the raw bytes and decodes
here: one identity, one gzip or one deflate coding, and every chunk is bounded
by the room the caller has left under its size cap. Anything else -- two
codings, br, zstd, an unknown token, bytes that do not match the coding, or a
stream that ends early -- is refused with :class:`BodyEncodingError` before a
byte of the body is used. The refusal is not a fallback: the body is not read.

A gzip body may hold more than one member (RFC 1952); a member is not a
coding, so such a body is read, with every member under the same cap.
"""

import zlib
from typing import Protocol, cast


class _Stream(Protocol):
    """One zlib stream, as this module uses it."""

    eof: bool
    unconsumed_tail: bytes
    unused_data: bytes

    def decompress(self, data: bytes, max_length: int = 0) -> bytes: ...


#: The coding of a body that carries none.
IDENTITY = "identity"

#: The codings this fetch decodes: one layer of gzip or deflate, or none.
SUPPORTED: frozenset[str] = frozenset({IDENTITY, "gzip", "deflate"})


class BodyEncodingError(Exception):
    """A body this fetch will not decode: a bad coding, a second layer or a broken stream."""


def codings(header: str | None) -> tuple[str, ...]:
    """The codings a ``Content-Encoding`` header names, lowercased, as they were applied."""
    if header is None:
        return ()
    return tuple(part.strip().lower() for part in header.split(",") if part.strip())


def _window(coding: str) -> int:
    """The zlib window that reads ``coding``: a gzip header only, or a zlib header for deflate."""
    return 16 + zlib.MAX_WBITS if coding == "gzip" else zlib.MAX_WBITS


class BodyDecoder:
    """One body's coding, decoded chunk by chunk, with the size cap as its bound."""

    def __init__(self, header: str | None) -> None:
        found: tuple[str, ...] = codings(header)
        if len(found) > 1:
            raise BodyEncodingError("the body carries more than one coding")
        self._coding: str = found[0] if found else IDENTITY
        if self._coding not in SUPPORTED:
            raise BodyEncodingError(f"the body is {self._coding} coded")
        self._window: int = 0 if self._coding == IDENTITY else _window(self._coding)
        self._stream: _Stream | None = None if self._window == 0 else self._new_stream()
        self._ended: bool = False

    @property
    def coding(self) -> str:
        """The one coding this body carries."""
        return self._coding

    def _new_stream(self) -> _Stream:
        """A fresh stream for this coding, which starts at the next gzip member."""
        return cast(_Stream, zlib.decompressobj(self._window))

    def decode(self, chunk: bytes, maximum: int) -> bytes:
        """At most ``maximum`` decoded bytes from ``chunk``, and no more than the stream holds.

        ``maximum`` is one more than the room the caller has left, so a body
        over its cap is seen as one byte over it rather than expanded whole.
        """
        if self._window == 0:
            return chunk[:maximum]
        parts: list[bytes] = []
        produced: int = 0
        pending: bytes = chunk
        while pending and produced < maximum:
            if self._ended:
                self._stream = self._new_stream()
                self._ended = False
            stream: _Stream | None = self._stream
            if stream is None:
                raise BodyEncodingError("the body has no coding to read")
            try:
                piece: bytes = stream.decompress(pending, maximum - produced)
            except zlib.error as error:
                raise BodyEncodingError("the body does not match its coding") from error
            parts.append(piece)
            produced += len(piece)
            if stream.eof:
                self._ended = True
                pending = stream.unused_data
            else:
                pending = stream.unconsumed_tail
                if not piece and pending:
                    raise BodyEncodingError("the body does not match its coding")
        return b"".join(parts)

    def finish(self) -> bytes:
        """Nothing left, or a refusal: a body that ended before its coding did is refused."""
        if self._window == 0 or self._ended:
            return b""
        raise BodyEncodingError("the body ended before its coding did")
