"""Unit tests: the pure rules of an unpacked extension (task 560).

The rules are read from Dot's ``browser/extensions.py`` at ``c72dfdb3e``: a
folder must hold a real ``manifest.json``, no link, and no more files or bytes
than an extension has; the copy's name is stable per folder, so Chrome's id for
an unpacked extension stays the same across loads; and the record is written
and read as one text, a damaged one refused with what to do instead.
"""

import json
from pathlib import Path

import pytest

from maxd.browser.driver.extension_rules import (
    MAX_EXTENSION_FILES,
    ExtensionRefusedError,
    LoadedExtension,
    TreeFacts,
    copy_folder_name,
    find_record,
    folder_refusal,
    loaded_from,
    manifest_refusal,
    records_from_json,
    records_json,
    with_loaded,
    without,
)


def _extension(folder: Path) -> Path:
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text('{"manifest_version": 3, "name": "Demo"}')
    return folder


def test_a_folder_with_a_manifest_is_an_extension(tmp_path: Path) -> None:
    assert manifest_refusal(_extension(tmp_path / "demo")) is None


def test_a_file_is_not_an_extension_folder(tmp_path: Path) -> None:
    path = tmp_path / "demo.zip"
    path.write_text("zip")
    with pytest.raises(ExtensionRefusedError) as refused:
        manifest_refusal(path)
    assert "is not a folder" in str(refused.value)


def test_a_folder_without_a_manifest_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "checkout"
    folder.mkdir()
    (folder / "README.md").write_text("not an extension")
    with pytest.raises(ExtensionRefusedError) as refused:
        manifest_refusal(folder)
    assert "holds no manifest.json" in str(refused.value)
    assert "dist" in str(refused.value)


def test_a_linked_manifest_is_refused(tmp_path: Path) -> None:
    real = _extension(tmp_path / "real")
    folder = tmp_path / "linked"
    folder.mkdir()
    (folder / "manifest.json").symlink_to(real / "manifest.json")
    with pytest.raises(ExtensionRefusedError):
        manifest_refusal(folder)


def test_a_folder_with_a_link_is_not_copied(tmp_path: Path) -> None:
    folder = _extension(tmp_path / "demo")
    (folder / "assets").symlink_to(tmp_path)
    refused = folder_refusal(folder, TreeFacts(files=1, size=10, links=("assets",)))
    assert refused is not None
    assert "symbolic links" in refused
    assert "assets" in refused


def test_a_folder_too_large_for_an_extension_is_refused(tmp_path: Path) -> None:
    folder = _extension(tmp_path / "demo")
    refused = folder_refusal(folder, TreeFacts(files=MAX_EXTENSION_FILES + 1, size=10, links=()))
    assert refused is not None
    assert "too large" in refused


def test_the_copy_name_is_stable_per_folder_and_differs_between_folders(
    tmp_path: Path,
) -> None:
    first = _extension(tmp_path / "one" / "demo")
    second = _extension(tmp_path / "two" / "demo")
    assert copy_folder_name(first) == copy_folder_name(first)
    assert copy_folder_name(first) != copy_folder_name(second)


def test_the_copy_name_keeps_a_readable_part(tmp_path: Path) -> None:
    folder = _extension(tmp_path / "my extension (beta)")
    name = copy_folder_name(folder)
    assert name.startswith("my-extension-beta-")
    assert " " not in name and "(" not in name


def test_loaded_from_takes_the_name_and_version_chrome_lists() -> None:
    listing = {"extensions": [{"id": "a" * 32, "name": "Demo", "version": "1.2"}]}
    loaded = loaded_from(listing, "a" * 32, Path("/src/demo"), Path("/profile/copy"))
    assert loaded.name == "Demo"
    assert loaded.version == "1.2"
    assert loaded.folder == "/profile/copy"


def test_loaded_from_refuses_an_extension_chrome_does_not_list() -> None:
    listing = {"extensions": [{"id": "a" * 32, "name": "Demo", "version": "1.2"}]}
    with pytest.raises(ExtensionRefusedError) as refused:
        loaded_from(listing, "b" * 32, Path("/src/demo"), Path("/profile/copy"))
    assert "does not list it" in str(refused.value)


def test_loaded_from_refuses_an_answer_of_another_shape() -> None:
    with pytest.raises(ExtensionRefusedError):
        loaded_from({"extensions": "soon"}, "a" * 32, Path("/src/demo"), Path("/copy"))


def _record(name: str, folder: str = "/copy/a") -> LoadedExtension:
    return LoadedExtension("a" * 32, name, "1.0", "/src/demo", folder)


def test_with_loaded_replaces_the_same_id_or_copy() -> None:
    first = _record("Demo", "/copy/a")
    other = LoadedExtension("b" * 32, "Other", "1.0", "/src/other", "/copy/b")
    again = _record("Demo 2", "/copy/a")
    assert with_loaded((first, other), again) == (other, again)


def test_without_and_find_record() -> None:
    record = _record("Demo")
    assert without((record,), "a" * 32) == ()
    assert find_record((record,), "a" * 32) == record


def test_find_record_lists_the_ids_it_has() -> None:
    with pytest.raises(ExtensionRefusedError) as refused:
        find_record((), "a" * 32)
    assert "No extension is loaded" in str(refused.value)


def test_the_record_goes_round() -> None:
    record = _record("Demo")
    assert records_from_json(records_json((record,)), Path("/p/max-extensions.json")) == (record,)


def test_a_damaged_record_is_refused_with_what_to_do() -> None:
    path = Path("/p/max-extensions.json")
    with pytest.raises(ExtensionRefusedError) as refused:
        records_from_json("{", path)
    assert str(path) in str(refused.value)
    assert "delete that file" in str(refused.value)


def test_a_record_missing_a_field_is_damaged() -> None:
    text = json.dumps({"extensions": [{"id": "a" * 32}]})
    with pytest.raises(ExtensionRefusedError):
        records_from_json(text, Path("/p/max-extensions.json"))
