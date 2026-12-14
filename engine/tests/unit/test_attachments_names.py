"""Unit tests: a file's name survives the wire and loses what it must not carry."""

import pytest

from maxd.attachments.limits import MAX_NAME_CHARS
from maxd.attachments.names import (
    InvalidName,
    decode_header_name,
    encode_header_name,
    sanitize_name,
)


def test_a_percent_encoded_name_round_trips() -> None:
    assert decode_header_name(encode_header_name("Rapor 2026 (son).pdf")) == "Rapor 2026 (son).pdf"
    assert decode_header_name("%C3%96dev%20plan%C4%B1.md") == "Ödev planı.md"


def test_a_missing_or_broken_header_is_refused() -> None:
    with pytest.raises(InvalidName, match="X-Max-Filename"):
        _ = decode_header_name(None)
    with pytest.raises(InvalidName, match="percent-encoded"):
        _ = decode_header_name("%FF%FE")
    with pytest.raises(InvalidName, match="empty"):
        _ = decode_header_name("%20%20")


def test_control_bidi_and_path_characters_are_dropped() -> None:
    """A name is only ever stored and shown, but a bidirectional override or a
    slash would still make it lie about itself."""
    assert sanitize_name("re\u202eport.pdf") == "report.pdf"
    assert sanitize_name("a\u200bb\u0000c.txt") == "abc.txt"
    assert sanitize_name("../../etc/passwd") == "..-..-etc-passwd"
    assert sanitize_name("..\\..\\x.txt") == "..-..-x.txt"
    assert sanitize_name("  spaced   out.pdf  ") == "spaced out.pdf"


def test_a_name_is_capped_and_never_empty() -> None:
    assert len(sanitize_name("a" * (MAX_NAME_CHARS + 50))) == MAX_NAME_CHARS
    with pytest.raises(InvalidName):
        _ = sanitize_name("\u200b\u0007")
