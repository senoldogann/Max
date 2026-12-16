"""Unit tests: the string-catalog merge driver.

The MaxKit and Mac catalogs were the most-conflicted files in the repository
(2026-12-13/14), and line merges left nine duplicate keys in the MaxKit catalog.
The driver merges key by key, so two branches that each add strings never
conflict, and a key both sides changed differently still does.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


merge = _load("merge_xcstrings")

_REPO = Path(__file__).resolve().parents[3]


def _entry(value: str) -> dict[str, object]:
    return {"localizations": {"tr": {"stringUnit": {"state": "translated", "value": value}}}}


def _catalog(strings: dict[str, object]) -> str:
    catalog = {"sourceLanguage": "en", "strings": strings, "version": "1.0"}
    return json.dumps(catalog, indent=2, ensure_ascii=False, separators=(",", " : ")) + "\n"


def test_keys_added_on_both_sides_are_unioned_in_order() -> None:
    base = _catalog({"A": _entry("a"), "C": _entry("c")})
    ours = _catalog({"A": _entry("a"), "B": _entry("b"), "C": _entry("c")})
    theirs = _catalog({"A": _entry("a"), "C": _entry("c"), "D": _entry("d")})
    result = merge.merge_catalogs(base, ours, theirs)
    assert result.conflicts == ()
    assert list(json.loads(result.text)["strings"]) == ["A", "B", "C", "D"]


def test_one_side_edit_and_one_side_delete_are_taken() -> None:
    base = _catalog({"A": _entry("a"), "B": _entry("b")})
    ours = _catalog({"A": _entry("a2"), "B": _entry("b")})
    theirs = _catalog({"A": _entry("a")})
    result = merge.merge_catalogs(base, ours, theirs)
    assert result.conflicts == ()
    assert json.loads(result.text)["strings"] == {"A": _entry("a2")}


def test_a_key_both_sides_changed_differently_is_a_conflict() -> None:
    base = _catalog({"A": _entry("a")})
    ours = _catalog({"A": _entry("ours")})
    theirs = _catalog({"A": _entry("theirs")})
    assert merge.merge_catalogs(base, ours, theirs).conflicts == ("A",)


def test_the_merge_is_canonical_even_when_one_side_is_not() -> None:
    """Task 647: a merge result is sorted, so the per-feature tables stay canonical."""
    base = _catalog({"A": _entry("a")})
    ours = (
        json.dumps({"strings": {"C": _entry("c"), "A": _entry("a")}, "version": "1.0"}, indent=4)
        + "\n"
    )
    theirs = _catalog({"A": _entry("a"), "B": _entry("b")})
    result = merge.merge_catalogs(base, ours, theirs)
    assert result.conflicts == ()
    assert list(json.loads(result.text)["strings"]) == ["A", "B", "C"]
    assert result.text == merge.canonical_text(result.text)


def test_identical_duplicates_collapse_and_differing_ones_refuse() -> None:
    text = '{\n  "strings" : {\n    "A" : {},\n    "A" : {}\n  }\n}\n'
    assert list(merge.parse_catalog(text)["strings"]) == ["A"]
    with pytest.raises(merge.DuplicateKeyError):
        merge.parse_catalog('{"strings": {"A": {}, "A": {"x": 1}}}')


@pytest.mark.parametrize("path", sorted(_REPO.glob("apps/**/*.xcstrings")))
def test_every_catalog_merges_with_itself_unchanged(path: Path) -> None:
    """A no-op merge rewrites no committed catalog, so the driver adds no churn."""
    text = path.read_text(encoding="utf-8")
    result = merge.merge_catalogs(text, text, text)
    assert result.conflicts == ()
    assert result.text == text


def test_driver_writes_ours_and_reports_conflicts_by_exit_code(tmp_path: Path) -> None:
    base, ours, theirs = (tmp_path / name for name in ("base", "ours", "theirs"))
    base.write_text(_catalog({"A": _entry("a")}), encoding="utf-8")
    ours.write_text(_catalog({"A": _entry("a"), "B": _entry("b")}), encoding="utf-8")
    theirs.write_text(_catalog({"A": _entry("a"), "C": _entry("c")}), encoding="utf-8")
    script = _SCRIPTS / "merge_xcstrings.py"
    run = [sys.executable, "-I", str(script), str(base), str(ours), str(theirs)]
    assert subprocess.run(run, check=False).returncode == 0
    assert list(json.loads(ours.read_text(encoding="utf-8"))["strings"]) == ["A", "B", "C"]
    theirs.write_text(_catalog({"A": _entry("x"), "C": _entry("c")}), encoding="utf-8")
    ours.write_text(_catalog({"A": _entry("y")}), encoding="utf-8")
    assert subprocess.run(run, check=False, capture_output=True).returncode == 1


def test_a_catalog_both_sides_added_merges_by_key(tmp_path: Path) -> None:
    """Git passes an empty ancestor when both branches add one catalog (add/add).

    The driver crashed on it with a JSONDecodeError, so git fell back to a
    line conflict. Found on the merge queue (landq), 2026-12-16: #755, #799 and #664.
    """
    base, ours, theirs = (tmp_path / name for name in ("base", "ours", "theirs"))
    base.write_text("", encoding="utf-8")
    ours.write_text(_catalog({"A": _entry("a"), "B": _entry("b")}), encoding="utf-8")
    theirs.write_text(_catalog({"A": _entry("a"), "C": _entry("c")}), encoding="utf-8")
    script = _SCRIPTS / "merge_xcstrings.py"
    run = [sys.executable, "-I", str(script), str(base), str(ours), str(theirs)]
    assert subprocess.run(run, check=False).returncode == 0
    assert list(json.loads(ours.read_text(encoding="utf-8"))["strings"]) == ["A", "B", "C"]
    ours.write_text(_catalog({"A": _entry("y")}), encoding="utf-8")
    theirs.write_text(_catalog({"A": _entry("x")}), encoding="utf-8")
    assert subprocess.run(run, check=False, capture_output=True).returncode == 1
