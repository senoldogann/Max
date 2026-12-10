"""Unit tests for seeding and reading SOUL.md and MEMORY.md."""

import logging
from pathlib import Path

import pytest

from maxd.memory import MEMORY_BUDGET_BYTES, MemoryFiles


def _templates(tmp_path: Path) -> Path:
    templates = tmp_path / "defaults"
    templates.mkdir()
    (templates / "SOUL.md").write_text("template soul\n", encoding="utf-8")
    (templates / "MEMORY.md").write_text("template memory\n", encoding="utf-8")
    return templates


def test_ensure_seeded_copies_missing_files_and_never_overwrites(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    files = MemoryFiles(data_dir, _templates(tmp_path))
    files.ensure_seeded()
    assert (data_dir / "SOUL.md").read_text(encoding="utf-8") == "template soul\n"
    assert (data_dir / "MEMORY.md").read_text(encoding="utf-8") == "template memory\n"

    (data_dir / "SOUL.md").write_text("owner soul\n", encoding="utf-8")
    files.ensure_seeded()
    assert (data_dir / "SOUL.md").read_text(encoding="utf-8") == "owner soul\n"


def test_ensure_seeded_missing_template_is_an_error_with_the_path(tmp_path: Path) -> None:
    templates = tmp_path / "defaults"
    templates.mkdir()
    (templates / "SOUL.md").write_text("template soul\n", encoding="utf-8")
    files = MemoryFiles(tmp_path / "data", templates)
    with pytest.raises(FileNotFoundError, match=r"MEMORY\.md") as error:
        files.ensure_seeded()
    assert str(templates / "MEMORY.md") in str(error.value)


def test_read_returns_current_text_and_warns_over_budget(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    data_dir = tmp_path / "data"
    files = MemoryFiles(data_dir, _templates(tmp_path))
    files.ensure_seeded()
    (data_dir / "SOUL.md").write_text("edited soul\n", encoding="utf-8")
    over_budget = "x" * (MEMORY_BUDGET_BYTES + 1)
    (data_dir / "MEMORY.md").write_text(over_budget, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="maxd.memory.files"):
        contents = files.read()

    assert contents.soul == "edited soul\n"
    assert contents.memory == over_budget
    record = next(r for r in caplog.records if r.msg == "memory_file_over_budget")
    assert record.__dict__["memory_bytes"] == MEMORY_BUDGET_BYTES + 1
    assert record.__dict__["budget_bytes"] == MEMORY_BUDGET_BYTES
