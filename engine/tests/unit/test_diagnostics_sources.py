"""Task 658: the archive can read only a stable, bounded diagnostic source snapshot."""

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.diagnostics.lines import RunFinalized
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from maxd.diagnostics.sources import DiagnosticsSourceError, SourceTooLarge, open_sources

AT = datetime(2026, 12, 15, 5, tzinfo=UTC)


def test_only_fixed_sources_are_read_oldest_first(tmp_path: Path) -> None:
    for suffix, line in ((".3", b"one\n"), (".1", b"two\n"), ("", b"three\n")):
        (tmp_path / (SINK_FILE_NAME + suffix)).write_bytes(line)
    (tmp_path / "engine-install.log").write_bytes(b"untouched\n")
    (tmp_path / (SINK_FILE_NAME + ".4")).write_bytes(b"untouched\n")
    with open_sources(tmp_path) as files:
        assert [line for source in files for line in source.lines()] == [
            b"one\n",
            b"two\n",
            b"three\n",
        ]
    with open_sources(tmp_path / "not-started") as files:
        assert not files


@pytest.mark.parametrize("kind", ["symlink", "fifo", "directory", "hardlink"])
def test_non_private_regular_sources_are_rejected(tmp_path: Path, kind: str) -> None:
    path = tmp_path / SINK_FILE_NAME
    if kind == "symlink":
        (tmp_path / "other").touch()
        path.symlink_to(tmp_path / "other")
    elif kind == "fifo":
        os.mkfifo(path)
    elif kind == "directory":
        path.mkdir()
    elif kind == "hardlink":
        (tmp_path / "other").touch()
        os.link(tmp_path / "other", path)
    with pytest.raises(DiagnosticsSourceError), open_sources(tmp_path):
        pytest.fail("accepted a non-private source")


def test_a_symlinked_log_directory_is_not_opened(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    with pytest.raises(DiagnosticsSourceError), open_sources(alias):
        pytest.fail("accepted a linked directory")


def test_source_and_line_limits_are_checked_before_returning_partial_data(tmp_path: Path) -> None:
    path = tmp_path / SINK_FILE_NAME
    with path.open("wb") as file:
        file.truncate(8 * 1024 * 1024 + 1)
    with pytest.raises(SourceTooLarge), open_sources(tmp_path):
        pytest.fail("accepted an oversized source")
    path.write_bytes(b"x" * (64 * 1024) + b"\n")
    with open_sources(tmp_path) as files, pytest.raises(SourceTooLarge):
        next(files[0].lines())


def test_captured_size_and_descriptors_survive_append_and_rotation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sink = DiagnosticsSink(tmp_path, lambda: AT)
    first = RunFinalized("00000000000040008000000000000001", "finished", 2.0, None)
    second = RunFinalized("00000000000040008000000000000002", "finished", 3.0, None)
    sink.write(first)
    with sink.open_snapshot() as files:
        sink.write(second)
        monkeypatch.setattr("maxd.diagnostics.sink.MAX_BYTES", 1)
        sink.write(second)
        snapshot = list(files[0].lines())
        assert len(snapshot) == 1
        assert first.run_id.encode() in snapshot[0]
        assert list(files[0].lines()) == snapshot


def test_snapshot_cannot_read_after_close(tmp_path: Path) -> None:
    (tmp_path / SINK_FILE_NAME).write_bytes(b"one\n")
    with open_sources(tmp_path) as files:
        assert list(files[0].lines()) == [b"one\n"]
    with pytest.raises(DiagnosticsSourceError, match="prefix"):
        list(files[0].lines())


def test_torn_last_line_is_visible_to_a_caller_as_incomplete(tmp_path: Path) -> None:
    (tmp_path / SINK_FILE_NAME).write_bytes(b"one\nunfinished")
    with open_sources(tmp_path) as files:
        assert list(files[0].lines()) == [b"one\n", b"unfinished"]


def test_truncated_source_is_not_silently_reported_as_empty(tmp_path: Path) -> None:
    path = tmp_path / SINK_FILE_NAME
    path.write_bytes(b"one\n")
    with open_sources(tmp_path) as files:
        path.write_bytes(b"")
        with pytest.raises(DiagnosticsSourceError, match="shrank"):
            list(files[0].lines())
