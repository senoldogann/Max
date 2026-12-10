"""Settings defaults and environment override."""

from pathlib import Path

from maxd.settings import Settings


def test_defaults() -> None:
    settings = Settings.from_env({})
    assert settings.data_dir == (Path.home() / "Library" / "Application Support" / "Max")
    assert settings.log_dir == (Path.home() / "Library" / "Logs" / "Max")
    assert settings.host == "127.0.0.1"
    assert settings.port == 8770


def test_data_dir_env_override(tmp_path: Path) -> None:
    settings = Settings.from_env({"MAX_DATA_DIR": str(tmp_path)})
    assert settings.data_dir == tmp_path
    assert settings.database_path == tmp_path / "maxd.sqlite3"


def test_log_dir_env_override(tmp_path: Path) -> None:
    settings = Settings.from_env({"MAX_LOG_DIR": str(tmp_path)})
    assert settings.log_dir == tmp_path
