"""Unit tests for seeding and reading IDENTITY.md, SOUL.md and MEMORY.md."""

import logging
import stat
from pathlib import Path

import pytest

from maxd.memory import (
    DEFAULT_TEMPLATES_DIR,
    IDENTITY_MAX_BYTES,
    MEMORY_BUDGET_BYTES,
    MemoryFiles,
    append_bullet_line,
    default_memory_text,
    normalize_trailing_newline,
)


def _templates(tmp_path: Path) -> Path:
    templates = tmp_path / "defaults"
    templates.mkdir()
    (templates / "IDENTITY.md").write_text("template identity\n", encoding="utf-8")
    (templates / "SOUL.md").write_text("template soul\n", encoding="utf-8")
    (templates / "MEMORY.md").write_text("template memory\n", encoding="utf-8")
    return templates


def test_ensure_seeded_copies_missing_files_and_never_overwrites(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    files = MemoryFiles(data_dir, _templates(tmp_path))
    files.ensure_seeded()
    assert stat.S_IMODE(data_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE((data_dir / "SOUL.md").stat().st_mode) == 0o600
    assert stat.S_IMODE((data_dir / "MEMORY.md").stat().st_mode) == 0o600
    assert (data_dir / "SOUL.md").read_text(encoding="utf-8") == "template soul\n"
    assert (data_dir / "MEMORY.md").read_text(encoding="utf-8") == "template memory\n"

    (data_dir / "SOUL.md").write_text("owner soul\n", encoding="utf-8")
    files.ensure_seeded()
    assert (data_dir / "SOUL.md").read_text(encoding="utf-8") == "owner soul\n"


def test_ensure_seeded_missing_template_is_an_error_with_the_path(tmp_path: Path) -> None:
    templates = tmp_path / "defaults"
    templates.mkdir()
    (templates / "IDENTITY.md").write_text("template identity\n", encoding="utf-8")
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


def test_read_warns_when_identity_is_over_its_limit(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Review of PR #423 (finding 6): an IDENTITY.md hand-edited past 8 KB was
    read with no warning, while MEMORY.md over its budget logs one."""
    data_dir = tmp_path / "data"
    files = MemoryFiles(data_dir, _templates(tmp_path))
    files.ensure_seeded()
    (data_dir / "IDENTITY.md").write_text("i" * (IDENTITY_MAX_BYTES + 1), encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="maxd.memory.files"):
        contents = files.read()

    assert len(contents.identity) == IDENTITY_MAX_BYTES + 1
    record = next(r for r in caplog.records if r.msg == "memory_file_over_budget")
    assert record.__dict__["path"].endswith("IDENTITY.md")
    assert record.__dict__["budget_bytes"] == IDENTITY_MAX_BYTES


def test_normalize_trailing_newline_keeps_exactly_one() -> None:
    assert normalize_trailing_newline("Be kind.") == "Be kind.\n"
    assert normalize_trailing_newline("Be kind.\n") == "Be kind.\n"
    assert normalize_trailing_newline("Be kind.\n\n\n") == "Be kind.\n"
    assert normalize_trailing_newline("") == ""
    assert normalize_trailing_newline("\n\n") == ""


def test_append_bullet_line_adds_one_bullet() -> None:
    assert append_bullet_line("", "Likes tea.") == "- Likes tea.\n"
    assert append_bullet_line("# Memory", "Likes tea.") == "# Memory\n- Likes tea.\n"
    assert append_bullet_line("# Memory\n", "Likes tea.") == "# Memory\n- Likes tea.\n"
    assert append_bullet_line("# Memory\n\n", "Likes tea.") == "# Memory\n\n- Likes tea.\n"


def test_append_bullet_line_collapses_text_to_one_line() -> None:
    assert append_bullet_line("", "Likes\n  tea   and coffee.") == "- Likes tea and coffee.\n"
    assert append_bullet_line("", "- Likes tea.") == "- Likes tea.\n"
    with pytest.raises(ValueError, match="needs text"):
        _ = append_bullet_line("", "  \n ")


def test_write_and_append_replace_files_without_temp_leftovers(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    files = MemoryFiles(data_dir, _templates(tmp_path))
    files.ensure_seeded()

    (data_dir / "SOUL.md").chmod(0o644)
    assert files.write("soul", "New soul") == len("New soul\n")
    assert stat.S_IMODE((data_dir / "SOUL.md").stat().st_mode) == 0o600
    assert (data_dir / "SOUL.md").read_text(encoding="utf-8") == "New soul\n"
    byte_count = len(files.append_memory("Likes tea.").data)
    assert byte_count == len("template memory\n- Likes tea.\n")
    assert files.read().memory == "template memory\n- Likes tea.\n"
    names = sorted(path.name for path in data_dir.iterdir())
    assert names == ["IDENTITY.md", "MEMORY.md", "SOUL.md"]


def test_default_memory_text_reads_the_shipped_template_from_the_package() -> None:
    # Package resources, not the plain DEFAULT_TEMPLATES_DIR path: a zipapp or
    # bundled app has the template but no directory on disk.
    text = default_memory_text("memory")

    assert text.strip()
    assert text == (DEFAULT_TEMPLATES_DIR / "MEMORY.md").read_text(encoding="utf-8")
