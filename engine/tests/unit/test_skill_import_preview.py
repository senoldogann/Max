"""Task 619: one explicitly selected skill file is only previewed."""

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from maxd.main import main
from maxd.skill_import_preview import MAX_SKILL_FILE_BYTES, PreviewError, preview_skill

_BODY = "Never echo this body from a preview.\n"
_TEXT = '---\nname: meeting-notes\ndescription: "One line: recap the meeting."\n---\n' + _BODY


def test_previews_static_fields_but_not_the_skill_body(tmp_path: Path) -> None:
    path = tmp_path / "SKILL.md"
    raw = _TEXT.replace("\n", "\r\n").encode()
    _ = path.write_bytes(raw)
    preview = preview_skill(path)
    assert preview.slug == "meeting-notes"
    assert preview.description == "One line: recap the meeting."
    assert preview.size_bytes == len(raw)
    assert path.read_bytes() == raw


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"\x00\x01", "not_text"),
        (b"\xff", "not_text"),
        (b"x" * (MAX_SKILL_FILE_BYTES + 1), "file_too_large"),
        (b"No front matter", "metadata_invalid"),
        (_TEXT.replace("name:", "allowed-tools:", 1).encode(), "metadata_invalid"),
        (_TEXT.replace("name: ", "name: duplicate\nname: ").encode(), "metadata_invalid"),
        (_TEXT.replace("meeting-notes", "clear").encode(), "skill_invalid"),
        ((_TEXT + "x" * 4097).encode(), "skill_invalid"),
        (_TEXT.replace(_BODY, " ").encode(), "skill_invalid"),
    ],
)
def test_bad_files_have_content_free_reasons(tmp_path: Path, raw: bytes, reason: str) -> None:
    path = tmp_path / "SKILL.md"
    _ = path.write_bytes(raw)
    with pytest.raises(PreviewError, match=f"^{reason}$"):
        _ = preview_skill(path)


def test_refuses_symlink_and_nonregular_without_opening_a_stream(tmp_path: Path) -> None:
    original = tmp_path / "real.md"
    _ = original.write_text(_TEXT)
    path = tmp_path / "SKILL.md"
    path.symlink_to(original)
    with pytest.raises(PreviewError, match=r"^symlink_not_allowed$"):
        _ = preview_skill(path)
    path.unlink()
    os.link(original, path)
    with pytest.raises(PreviewError, match=r"^hardlink_not_allowed$"):
        _ = preview_skill(path)
    path.unlink()
    os.mkfifo(path)
    with pytest.raises(PreviewError, match=r"^not_regular_file$"):
        _ = preview_skill(path)


def test_cli_exits_before_settings_or_daemon_and_does_not_read_siblings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "SKILL.md"
    _ = path.write_text(_TEXT)
    neighbor = tmp_path / "mcp.json"
    _ = neighbor.write_text("neighbor-must-not-be-in-output")
    with patch("maxd.main.Settings.load", side_effect=AssertionError("not a daemon command")):
        main(["--preview-skill-import", str(path)])
        with pytest.raises(SystemExit) as invalid:
            main(["--preview-skill-import", "--apply", str(path)])
    out = capsys.readouterr()
    assert invalid.value.code == 2
    assert json.loads(out.out) == {
        "slug": "meeting-notes",
        "description": "One line: recap the meeting.",
        "size_bytes": len(_TEXT.encode()),
    }
    assert out.err.strip() == "Usage: maxd --preview-skill-import PATH/TO/SKILL.md"
    assert _BODY.strip() not in out.out
    assert "neighbor-must-not-be-in-output" not in out.out
    assert sorted(p.name for p in tmp_path.iterdir()) == ["SKILL.md", "mcp.json"]


def test_cli_refusal_does_not_echo_the_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "private-directory-name" / "SKILL.md"
    with pytest.raises(SystemExit) as refused:
        main(["--preview-skill-import", str(path)])
    assert refused.value.code == 1
    assert capsys.readouterr().err.strip() == "Cannot preview skill (file_unreadable)."
