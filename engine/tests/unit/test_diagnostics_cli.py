"""The two command lines that write a bundle: the flags and their refusals."""

import sys
from pathlib import Path
from uuid import uuid4

import pytest

from maxd.diagnostics.export_cli import parse_arguments, run
from maxd.report_cli import parse_arguments as parse_reports
from maxd.settings import Settings


def _settings(tmp_path: Path) -> Settings:
    return Settings.from_env(
        {"MAX_DATA_DIR": str(tmp_path / "data"), "MAX_LOG_DIR": str(tmp_path / "logs")}
    )


def test_the_flags_need_a_report() -> None:
    with pytest.raises(SystemExit):
        parse_arguments(["--out", "bundle.zip", "--with-note"])


def test_a_plain_export_needs_only_a_destination(tmp_path: Path) -> None:
    parsed = parse_arguments(["--out", str(tmp_path / "bundle.zip")])

    assert parsed.report is None
    assert parsed.with_note is False
    assert parsed.with_screenshot is False


def test_the_export_subcommand_takes_the_same_flags() -> None:
    key = uuid4()
    command = parse_reports(["export", str(key), "--out", "bundle.zip", "--with-screenshot"])

    assert command.key == key
    assert command.out == Path("bundle.zip")
    assert command.with_screenshot is True
    assert command.with_note is False


def test_a_bad_id_is_a_parser_error() -> None:
    with pytest.raises(SystemExit):
        parse_reports(["export", "../../etc/passwd", "--out", "bundle.zip"])


def test_a_missing_report_leaves_no_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = _settings(tmp_path)
    destination = tmp_path / "bundle.zip"

    code = run(["--out", str(destination), "--report", str(uuid4())], settings)

    assert code == 1
    assert not destination.exists()
    assert "No Max database at" in capsys.readouterr().err


def test_a_plain_export_writes_the_file(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.log_dir.mkdir(parents=True, exist_ok=True)

    code = run(["--out", str(tmp_path / "bundle.zip")], settings)

    assert code == 0
    assert (tmp_path / "bundle.zip").is_file()
    assert (tmp_path / "bundle.zip").stat().st_mode & 0o777 == 0o600
    assert sys.stderr is not None
