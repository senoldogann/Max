"""The mac_tcc marker keeps TCC/GUI-gated tests off headless CI (task 874).

GitHub's macOS runners cannot answer Automation approval dialogs or give
a test GUI focus, so those tests hung and kept the mac job permanently
red. CI deselects them with ``not mac_tcc``; a real Mac still collects
them under ``-m mac``.
"""

import subprocess
import sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[2]
_FILES = [
    "tests/integration/test_apple_script_mac.py",
    "tests/integration/test_desktop_mac.py",
    "tests/integration/test_safari_mac.py",
    "tests/integration/test_pointer_mac.py",
]
_GATED = [
    "test_notes_round_trip",
    "test_textedit_look_type_and_read",
    "test_safari_opens_reads_and_clicks_a_link",
    "test_the_panel_shows_and_hides_for_a_model_capture",
]


def _collected(markexpr: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", markexpr, *_FILES],
        cwd=_ENGINE,
        capture_output=True,
        text=True,
        timeout=110,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def test_ci_expression_excludes_the_tcc_gated_tests() -> None:
    collected = _collected("mac and not live and not mac_tcc")
    for name in _GATED:
        assert name not in collected


def test_mac_expression_still_collects_the_tcc_gated_tests() -> None:
    collected = _collected("mac")
    for name in _GATED:
        assert name in collected
