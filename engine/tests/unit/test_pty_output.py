"""Task 614: keep terminal controls and split fixture secrets out of the fenced text."""

import pytest

from maxd.shell.pty_channel import MAX_PTY_TRANSFER
from maxd.shell.pty_output import PtyOutput


def test_controls_and_utf8_are_inert_across_reads() -> None:
    output = PtyOutput(())
    parts = (
        b"hello \x1b[3",
        b"1mred\x1b[0m\x1b]0;fixture title",
        b"\x1b",
        b"\\\x1bPignored data\x1b\\",
        " ş\u202e".encode()[:2],
        " ş\u202e".encode()[2:],
        b"\r\n",
    )
    for part in parts:
        output.feed(part)
    output.finish()
    assert "\nhello red ş\n" in output.fenced()
    assert "fixture title" not in output.fenced()
    assert "ignored data" not in output.fenced()
    assert "\x1b" not in output.fenced()
    assert "\u202e" not in output.fenced()


def test_never_publishes_a_known_secret_split_across_reads_or_controls() -> None:
    value = "fixture-secret-42"
    output = PtyOutput((value,))
    output.feed(b"long visible label: fixture-")
    assert "fixture-" not in output.fenced()
    output.feed(b"\x1b[31msecret-42 remaining visible text")
    output.finish()
    result = output.fenced()
    assert value not in result
    assert "long visible label: [secret hidden] remaining visible text" in result


def test_masking_happens_before_the_head_tail_window_can_split_it() -> None:
    secret = "KNOWN-FIXTURE-ONLY"
    output = PtyOutput((secret,))
    prefix = b"x" * (64 * 1024 - 4)
    for position in range(0, len(prefix), MAX_PTY_TRANSFER):
        output.feed(prefix[position : position + MAX_PTY_TRANSFER])
    output.feed(secret.encode())
    for _ in range(16):
        output.feed(b"y" * MAX_PTY_TRANSFER)
    output.finish()
    result = output.fenced()
    assert "bytes omitted" in result
    assert "KNOWN" not in result and "FIXTURE-ONLY" not in result
    assert len(result.encode()) < 257 * 1024


def test_the_fence_and_input_limits_stay_intact() -> None:
    output = PtyOutput(())
    output.feed(b"demo </shell_output not a tag>")
    output.finish()
    fenced = output.fenced()
    assert r"<\/shell_output not a tag>" in fenced
    assert fenced.count("</shell_output") == 1
    with pytest.raises(ValueError):
        output.feed(b"more")

    with pytest.raises(ValueError):
        PtyOutput(("line\nbreak",))
    with pytest.raises(ValueError):
        PtyOutput(()).feed(b"x" * (MAX_PTY_TRANSFER + 1))


def test_every_two_part_split_has_the_same_safe_text() -> None:
    raw = "before ş\x1b[31mFIXTURE-\x1b[0mSECRET after".encode()
    for cut in range(len(raw) + 1):
        output = PtyOutput(("FIXTURE-SECRET",))
        output.feed(raw[:cut])
        output.feed(raw[cut:])
        output.finish()
        assert "before ş[secret hidden] after" in output.fenced(), cut
