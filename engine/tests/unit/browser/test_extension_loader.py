"""Unit tests: the extension loader's CDP calls, copies and record (task 560).

No Chromium runs here: a fake CDP session records the commands and answers the
``Extensions`` domain's two methods. The loader's promise is that Chrome loads
a copy Max made (never the owner's folder), that a refused load leaves no copy
or record behind, and that a recorded extension is loaded again at the next
start.
"""

import asyncio
from pathlib import Path

import pytest
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.extension_rules import ExtensionRefusedError, LoadedExtension
from maxd.browser.driver.extensions import COPIES_NAME, RECORD_NAME, ExtensionLoader, read_records
from maxd.browser.driver.types import BrowserDriverError

EXTENSION_ID = "a" * 32


class FakeCdp:
    """Records the CDP commands and answers the ``Extensions`` domain."""

    def __init__(self, fails: bool = False) -> None:
        self.commands: list[tuple[str, dict[str, object]]] = []
        self.fails = fails

    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object] | None:
        self.commands.append((method, params or {}))
        if method == "Extensions.loadUnpacked":
            if self.fails:
                raise PlaywrightError("Chrome does not know Extensions.loadUnpacked")
            return {"id": EXTENSION_ID}
        if method == "Extensions.getExtensions":
            return {"extensions": [{"id": EXTENSION_ID, "name": "Demo", "version": "1.0"}]}
        return None


def _extension(folder: Path) -> Path:
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text('{"manifest_version": 3, "name": "Demo"}')
    (folder / "background.js").write_text("console.log('hi')")
    return folder


def _loader(profile: Path, cdp: FakeCdp) -> ExtensionLoader:
    async def open_cdp() -> FakeCdp:
        return cdp

    return ExtensionLoader(profile, open_cdp)


def test_a_load_copies_the_folder_and_loads_the_copy(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    source = _extension(tmp_path / "demo")
    cdp = FakeCdp()
    loader = _loader(profile, cdp)

    loaded = asyncio.run(loader.load(source))

    assert loaded.id == EXTENSION_ID
    copy_path = cdp.commands[0][1]["path"]
    assert isinstance(copy_path, str)
    assert copy_path.startswith(str(profile / COPIES_NAME))
    assert Path(copy_path).is_dir()
    assert (Path(copy_path) / "background.js").is_file()
    assert cdp.commands[0][0] == "Extensions.loadUnpacked"
    assert [method for method, _ in cdp.commands] == [
        "Extensions.loadUnpacked",
        "Extensions.getExtensions",
    ]


def test_a_load_alone_writes_no_record(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    loader = _loader(profile, FakeCdp())

    asyncio.run(loader.load(_extension(tmp_path / "demo")))

    assert not (profile / RECORD_NAME).exists()


def test_remembering_writes_the_record_and_the_copy(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    loader = _loader(profile, FakeCdp())
    loaded = asyncio.run(loader.load(_extension(tmp_path / "demo")))

    asyncio.run(loader.remember(loaded))

    assert read_records(profile) == (loaded,)
    assert (profile / RECORD_NAME).read_text().endswith("\n")


def test_the_same_folder_loaded_twice_keeps_one_copy_and_one_record(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    source = _extension(tmp_path / "demo")
    cdp = FakeCdp()
    loader = _loader(profile, cdp)

    first = asyncio.run(loader.load(source))
    asyncio.run(loader.remember(first))
    second = asyncio.run(loader.load(source))
    asyncio.run(loader.remember(second))

    assert cdp.commands[0][1]["path"] == cdp.commands[2][1]["path"]
    assert read_records(profile) == (second,)
    assert len([path for path in (profile / COPIES_NAME).iterdir()]) == 1


def test_a_refused_load_leaves_no_copy_and_no_record(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    loader = _loader(profile, FakeCdp(fails=True))

    with pytest.raises(BrowserDriverError):
        asyncio.run(loader.load(_extension(tmp_path / "demo")))

    copies = profile / COPIES_NAME
    assert not copies.exists() or not any(copies.iterdir())
    assert not (profile / RECORD_NAME).exists()


def test_a_folder_with_a_link_is_refused_before_chrome_is_asked(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    source = _extension(tmp_path / "demo")
    (source / "assets").symlink_to(tmp_path)
    cdp = FakeCdp()

    with pytest.raises(ExtensionRefusedError):
        asyncio.run(_loader(profile, cdp).load(source))

    assert cdp.commands == []


def test_a_removed_extension_loses_its_copy_and_its_record(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    loader = _loader(profile, FakeCdp())
    loaded = asyncio.run(loader.load(_extension(tmp_path / "demo")))
    asyncio.run(loader.remember(loaded))

    removed = asyncio.run(loader.remove(EXTENSION_ID))

    assert removed == loaded
    assert not Path(loaded.folder).exists()
    assert read_records(profile) == ()


def test_removing_an_unknown_id_lists_the_ids_it_has(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    loader = _loader(profile, FakeCdp())
    loaded = asyncio.run(loader.load(_extension(tmp_path / "demo")))
    asyncio.run(loader.remember(loaded))

    with pytest.raises(ExtensionRefusedError) as refused:
        asyncio.run(loader.remove("b" * 32))

    assert EXTENSION_ID in str(refused.value)


def test_a_start_loads_the_records_again(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    first = FakeCdp()
    loaded = asyncio.run(_loader(profile, first).load(_extension(tmp_path / "demo")))
    asyncio.run(_loader(profile, first).remember(loaded))

    second = FakeCdp()
    missed = asyncio.run(_loader(profile, second).reload_at_start())

    assert missed == {}
    assert [method for method, _ in second.commands] == ["Extensions.loadUnpacked"]
    assert second.commands[0][1]["path"] == loaded.folder


def test_a_start_reports_a_record_whose_copy_is_gone(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    loaded = LoadedExtension(EXTENSION_ID, "Demo", "1.0", "/src/demo", str(profile / "gone"))

    async def records() -> tuple[LoadedExtension, ...]:
        return (loaded,)

    loader = _loader(profile, FakeCdp())
    loader.records = records  # type: ignore[method-assign]

    missed = asyncio.run(loader.reload_at_start())

    assert "gone" in missed[EXTENSION_ID]
