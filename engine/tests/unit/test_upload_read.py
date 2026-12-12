"""Unit tests: reading the files an upload sends (tasks 327).

The read happens once, after all the checks, from the file's own inode, with
one named cap; the browser gets buffers, never paths.
"""

from pathlib import Path

from maxd.agent.tools.upload_read import (
    MAX_UPLOAD_BYTES,
    on_disk_path,
    read_payloads,
    read_upload,
)


def test_a_small_file_reads_whole(tmp_path: Path) -> None:
    file = tmp_path / "notes.txt"
    file.write_bytes(b"owner's own notes")
    assert read_upload(file, MAX_UPLOAD_BYTES) == b"owner's own notes"


def test_a_file_over_the_cap_is_refused_naming_the_limit(tmp_path: Path) -> None:
    file = tmp_path / "big.bin"
    file.write_bytes(b"x" * 20)
    refused = read_upload(file, 10)
    assert isinstance(refused, str) and "larger than 10 bytes" in refused


def test_a_link_is_not_followed_at_the_read(tmp_path: Path) -> None:
    target = tmp_path / "real.txt"
    target.write_text("real")
    link = tmp_path / "alias.txt"
    link.symlink_to(target)
    refused = read_upload(link, MAX_UPLOAD_BYTES)
    assert isinstance(refused, str) and "cannot read" in refused


def test_a_folder_is_not_a_file(tmp_path: Path) -> None:
    refused = read_upload(tmp_path, MAX_UPLOAD_BYTES)
    assert isinstance(refused, str) and "no file" in refused


def test_a_missing_file_is_not_read(tmp_path: Path) -> None:
    refused = read_upload(tmp_path / "gone.txt", MAX_UPLOAD_BYTES)
    assert isinstance(refused, str) and "cannot read" in refused


def test_payloads_carry_names_types_and_bytes(tmp_path: Path) -> None:
    text = tmp_path / "a.csv"
    text.write_bytes(b"a,b\n")
    blob = tmp_path / "b.unknownext"
    blob.write_bytes(b"\x00\x01")
    payloads = read_payloads([text, blob], MAX_UPLOAD_BYTES)
    assert not isinstance(payloads, str)
    assert payloads[0]["name"] == "a.csv" and payloads[0]["buffer"] == b"a,b\n"
    assert payloads[0]["mimeType"] == "text/csv"
    assert payloads[1]["mimeType"] == "application/octet-stream"


def test_on_disk_path_is_the_resolved_path_here(tmp_path: Path) -> None:
    """On this Linux VM the disk spells names as resolved (task 327); the macOS
    spelling comes from F_GETPATH behind the adapter and is not testable here."""
    file = tmp_path / "MixedCase.txt"
    file.write_text("x")
    assert on_disk_path(file.resolve()) == file.resolve()
