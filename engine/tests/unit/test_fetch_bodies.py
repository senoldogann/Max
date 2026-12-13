"""The body decoder behind the fetch: one layer, bounded, and anything else refused.

Task 325 round 2.

These tests need no server: they push bytes through
:class:`maxd.net.bodies.BodyDecoder`, which is where the nested-gzip blocker
lived. The fetch tests in ``test_fetch_pinning.py`` cover the same rules over
a real socket.
"""

import gzip
import zlib

import pytest

from maxd.net.bodies import BodyDecoder, BodyEncodingError, codings


def test_no_header_is_identity() -> None:
    decoder = BodyDecoder(None)
    assert decoder.coding == "identity"
    assert decoder.decode(b"duz metin", 100) == b"duz metin"
    assert decoder.finish() == b""


def test_one_gzip_layer_is_decoded() -> None:
    decoder = BodyDecoder("gzip")
    packed = gzip.compress(b"merhaba")
    assert decoder.decode(packed, 100) == b"merhaba"
    assert decoder.finish() == b""


def test_one_deflate_layer_is_decoded() -> None:
    decoder = BodyDecoder("deflate")
    assert decoder.decode(zlib.compress(b"merhaba"), 100) == b"merhaba"


def test_a_lowercase_or_spaced_header_is_read() -> None:
    assert codings(" GZip ") == ("gzip",)


@pytest.mark.parametrize("header", ("gzip, gzip", "identity, gzip", "gzip, deflate"))
def test_more_than_one_layer_is_refused(header: str) -> None:
    with pytest.raises(BodyEncodingError):
        BodyDecoder(header)


@pytest.mark.parametrize("header", ("br", "zstd", "compress", "unknown"))
def test_an_unknown_coding_is_refused(header: str) -> None:
    with pytest.raises(BodyEncodingError):
        BodyDecoder(header)


def test_the_output_never_passes_the_limit_the_caller_gave() -> None:
    """The limit is one byte over the room left, so the cap sees the overflow and stops."""
    packed = gzip.compress(b"\0" * (1024 * 1024))
    decoder = BodyDecoder("gzip")
    out = decoder.decode(packed, 1024)
    assert len(out) == 1024


def test_a_single_layer_bomb_is_cut_rather_than_expanded_whole() -> None:
    decoder = BodyDecoder("gzip")
    packed = gzip.compress(b"\0" * (64 * 1024 * 1024))
    out = decoder.decode(packed, 5 * 1024 * 1024 + 1)
    assert len(out) == 5 * 1024 * 1024 + 1


def test_a_stream_that_ends_early_is_refused() -> None:
    packed = gzip.compress(b"\0" * 4096)
    decoder = BodyDecoder("gzip")
    decoder.decode(packed[: len(packed) - 8], 10_000)
    with pytest.raises(BodyEncodingError):
        decoder.finish()


def test_bytes_that_do_not_match_the_coding_are_refused() -> None:
    with pytest.raises(BodyEncodingError):
        BodyDecoder("gzip").decode(b"not a gzip stream", 100)


def test_a_gzip_body_of_two_members_is_read_under_one_cap() -> None:
    """A member is not a coding (RFC 1952): both arrive, bounded as one body."""
    decoder = BodyDecoder("gzip")
    packed = gzip.compress(b"bir") + gzip.compress(b"iki")
    assert decoder.decode(packed, 100) == b"biriki"
    assert decoder.finish() == b""


def test_a_multi_member_body_is_cut_at_the_limit_too() -> None:
    decoder = BodyDecoder("gzip")
    packed = b"".join(gzip.compress(b"\0" * (4 * 1024 * 1024)) for _ in range(4))
    assert len(decoder.decode(packed, 5 * 1024 * 1024 + 1)) == 5 * 1024 * 1024 + 1
