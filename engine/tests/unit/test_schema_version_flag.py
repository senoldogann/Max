"""``maxd --schema-version`` reports the store schema without starting the engine."""

from pathlib import Path

import pytest

from maxd.main import SCHEMA_VERSION_FLAG, main
from maxd.store import migrations


def test_the_flag_prints_the_migration_count_and_touches_no_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    data_dir = tmp_path / "data"
    monkeypatch.setenv("MAX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("MAX_LOG_DIR", str(tmp_path / "logs"))

    main([SCHEMA_VERSION_FLAG])

    assert capsys.readouterr().out == f"{len(migrations.MIGRATIONS)}\n"
    assert not data_dir.exists()
    assert not (tmp_path / "logs").exists()


def test_the_console_script_reads_the_flag_from_argv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("MAX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr("sys.argv", ["maxd", "--schema-version"])

    main()

    assert capsys.readouterr().out.strip() == str(len(migrations.MIGRATIONS))
    assert not (tmp_path / "data").exists()
