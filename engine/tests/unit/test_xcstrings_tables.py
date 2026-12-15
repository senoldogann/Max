"""Unit tests: the apps' string tables, one folder (one bundle) at a time.

Task 647 split MaxKit's single `Localizable.xcstrings`, the most-conflicted
file in the repository, into one table per feature plus `Shared`. A key in
two tables of one bundle is a trap: a lookup names one table, so the other
copy drifts unseen. Every table is kept in canonical form (sorted keys,
Xcode's layout), the form the merge driver writes, so merges stay key by key.
"""

import importlib.util
import json
import sys
from collections import defaultdict
from pathlib import Path
from types import ModuleType

import pytest

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "engine" / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


merge = _load("merge_xcstrings")

_CATALOGS = sorted(_REPO.glob("apps/**/*.xcstrings"))
_BUNDLES = sorted({path.parent for path in _CATALOGS})

# Keys two tables of one bundle define on purpose, with different words: the
# recovery row's "Searching the web" (Chat) and the live action line's
# (ActivityActions) are translated differently. Each pair must stay different;
# identical copies belong in one table.
_DIFFERENT_ON_PURPOSE = {
    ("apps/MaxKit/Sources/MaxKit/Resources", "Searching the web"): {"ActivityActions", "Chat"},
}


def _strings(path: Path) -> dict[str, object]:
    catalog: dict[str, dict[str, object]] = json.loads(path.read_text(encoding="utf-8"))
    return catalog["strings"]


def test_the_apps_have_their_tables() -> None:
    names = {path.relative_to(_REPO).as_posix() for path in _CATALOGS}
    assert "apps/MaxKit/Sources/MaxKit/Resources/Shared.xcstrings" in names
    assert "apps/ios/Localizable.xcstrings" in names
    assert "apps/mac/Localizable.xcstrings" in names


@pytest.mark.parametrize("bundle", _BUNDLES, ids=lambda path: path.relative_to(_REPO).as_posix())
def test_no_key_is_defined_in_two_tables_of_one_bundle(bundle: Path) -> None:
    folder = bundle.relative_to(_REPO).as_posix()
    tables: dict[str, dict[str, object]] = defaultdict(dict)
    for path in sorted(bundle.glob("*.xcstrings")):
        for key, entry in _strings(path).items():
            tables[key][path.stem] = entry
    duplicates = {key: sorted(by_table) for key, by_table in tables.items() if len(by_table) > 1}
    allowed = {
        key: sorted(names)
        for (where, key), names in _DIFFERENT_ON_PURPOSE.items()
        if where == folder
    }
    assert duplicates == allowed
    for key in allowed:
        entries = [json.dumps(entry, sort_keys=True) for entry in tables[key].values()]
        assert len(set(entries)) == len(entries), f"{key!r} is the same in {allowed[key]}: keep one"


@pytest.mark.parametrize("path", _CATALOGS, ids=lambda path: path.relative_to(_REPO).as_posix())
def test_every_table_is_in_canonical_form(path: Path) -> None:
    """Fix a failure with `python3 engine/scripts/merge_xcstrings.py --canonical <file>`."""
    text = path.read_text(encoding="utf-8")
    assert text == merge.canonical_text(text)


def test_the_canonical_rewrite_sorts_keys_and_keeps_every_value(tmp_path: Path) -> None:
    catalog = tmp_path / "Feature.xcstrings"
    strings = {
        "b": {"localizations": {"tr": {"stringUnit": {"value": "B", "state": "translated"}}}},
        "a": {},
    }
    catalog.write_text(
        json.dumps({"version": "1.0", "strings": strings, "sourceLanguage": "en"}), encoding="utf-8"
    )
    assert merge.main(["--canonical", str(catalog)]) == 0
    text = catalog.read_text(encoding="utf-8")
    assert list(json.loads(text)) == ["sourceLanguage", "strings", "version"]
    assert list(json.loads(text)["strings"]) == ["a", "b"]
    assert json.loads(text)["strings"] == strings
    assert '"state" : "translated",\n' in text
