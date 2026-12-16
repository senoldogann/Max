"""Pytest must never resolve the owner's production log directory (task 837)."""

import os
from pathlib import Path

import pytest

from maxd import settings as settings_module
from maxd.settings import Settings


def test_pytest_defaults_max_log_dir_to_tmp_path(tmp_path: Path) -> None:
    assert os.environ["MAX_LOG_DIR"] == str(tmp_path)
    assert Settings.from_env(os.environ).log_dir == tmp_path
    assert tmp_path != Path.home() / "Library" / "Logs" / "Max"


def test_pytest_never_resolves_the_production_log_dir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fails if a test reaches ``~/Library/Logs/Max`` through the default path."""

    def production_default() -> Path:
        raise AssertionError("pytest resolved the production ~/Library/Logs/Max")

    monkeypatch.setattr(settings_module, "_default_log_dir", production_default)
    assert Settings.from_env(os.environ).log_dir == Path(os.environ["MAX_LOG_DIR"])
