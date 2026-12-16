"""Unit tests: the profile store and Incognito cleanup (task 556).

Ported from Dot's ``browser/profiles.py`` at c72dfdb3e: several profiles,
one in use, an Incognito one whose folder is emptied, per-profile zoom.
"""

import asyncio
import json
import math
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import BrowserContext, Page, Playwright

from maxd.browser.driver import session_lifecycle as session_lifecycle_module
from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import BrowserConfig
from maxd.browser.profiles import (
    MAX_ADDED_PROFILES,
    ProfileInvalidError,
    ProfileNotFoundError,
    ProfileStore,
    write_default_zoom,
    zoom_level,
)


def _store(tmp_path: Path) -> ProfileStore:
    return ProfileStore(tmp_path, tmp_path / "chrome-profile")


def test_default_and_incognito_are_listed_and_default_is_in_use(tmp_path: Path) -> None:
    views = _store(tmp_path).list_profiles()
    assert [(view.name, view.kind, view.in_use) for view in views] == [
        ("default", "default", True),
        ("incognito", "incognito", False),
    ]
    assert all(view.zoom_percent == 100 for view in views)


def test_added_profiles_live_in_their_own_folders(tmp_path: Path) -> None:
    store = _store(tmp_path)
    views = store.add("Work")
    store.add("banking")
    assert [view.name for view in views] == ["default", "incognito", "Work"]
    assert store.profile_dir("Work") == tmp_path / "chrome-profiles" / "Work"
    assert store.profile_dir("Work").is_dir()
    assert store.profile_dir("default") == tmp_path / "chrome-profile"
    assert store.profile_dir("incognito") == tmp_path / "chrome-incognito"
    assert [view.name for view in store.list_profiles()] == [
        "default",
        "incognito",
        "Work",
        "banking",
    ]


@pytest.mark.parametrize(
    "name", ["", " Work", "Work ", "../escape", "a/b", "dot.name", "-dash", "x" * 45]
)
def test_a_name_that_cannot_be_a_folder_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(ProfileInvalidError):
        _store(tmp_path).add(name)
    assert not (tmp_path / "chrome-profiles").exists()


def test_reserved_and_duplicate_names_are_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for name in ("default", "Default", "incognito", "INCOGNITO"):
        with pytest.raises(ProfileInvalidError):
            store.add(name)
    store.add("Work")
    with pytest.raises(ProfileInvalidError):
        store.add("work")


def test_at_most_24_profiles_can_be_added(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for index in range(MAX_ADDED_PROFILES):
        store.add(f"profile {index}")
    with pytest.raises(ProfileInvalidError):
        store.add("one more")


def test_the_choice_survives_a_restart(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.add("Work")
    views = store.select("Work")
    assert next(view.name for view in views if view.in_use) == "Work"
    # A new store over the same data directory is the restart.
    assert _store(tmp_path).in_use() == "Work"
    saved = json.loads((tmp_path / "browser-profiles.json").read_text(encoding="utf-8"))
    assert saved["profile"] == "Work"


def test_selecting_an_unknown_profile_is_not_found(tmp_path: Path) -> None:
    with pytest.raises(ProfileNotFoundError):
        _store(tmp_path).select("nope")


def test_a_choice_whose_folder_is_gone_falls_back_to_default(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.add("Work")
    store.select("Work")
    (tmp_path / "chrome-profiles" / "Work").rmdir()
    assert store.in_use() == "default"


def test_delete_removes_an_added_profile_and_its_zoom(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.add("Work")
    store.set_zoom("Work", 125)
    kept = store.profile_dir("Work") / "Cookies"
    kept.write_text("secret", encoding="utf-8")
    views = store.delete("Work")
    assert [view.name for view in views] == ["default", "incognito"]
    assert not store.profile_dir("Work").exists()
    saved = json.loads((tmp_path / "browser-profiles.json").read_text(encoding="utf-8"))
    assert "Work" not in saved["zoom"]


def test_default_incognito_and_the_profile_in_use_stay(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.add("Work")
    store.select("Work")
    for name in ("default", "incognito", "Work"):
        with pytest.raises(ProfileInvalidError):
            store.delete(name)
    with pytest.raises(ProfileNotFoundError):
        store.delete("nope")


def test_zoom_is_per_profile_and_survives_a_restart(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.add("Work")
    store.set_zoom("Work", 150)
    store.set_zoom("incognito", 80)
    views = {view.name: view.zoom_percent for view in _store(tmp_path).list_profiles()}
    assert views == {"default": 100, "incognito": 80, "Work": 150}
    with pytest.raises(ProfileInvalidError):
        store.set_zoom("Work", 10)
    with pytest.raises(ProfileNotFoundError):
        store.set_zoom("nope", 100)


def test_empty_incognito_removes_what_chrome_kept(tmp_path: Path) -> None:
    store = _store(tmp_path)
    folder = store.profile_dir("incognito")
    (folder / "Default").mkdir(parents=True)
    (folder / "Default" / "Cookies").write_text("secret", encoding="utf-8")
    store.empty_incognito()
    assert not folder.exists()
    store.empty_incognito()  # Nothing there is nothing to delete.


def test_write_default_zoom_writes_chromes_word_and_keeps_the_rest(tmp_path: Path) -> None:
    folder = tmp_path / "profile"
    preferences = folder / "Default" / "Preferences"
    preferences.parent.mkdir(parents=True)
    preferences.write_text(
        json.dumps({"profile": {"name": "Person 1"}, "partition": {"other": 1}}),
        encoding="utf-8",
    )
    write_default_zoom(folder, 125)
    kept = json.loads(preferences.read_text(encoding="utf-8"))
    assert kept["profile"] == {"name": "Person 1"}
    assert kept["partition"]["other"] == 1
    level = kept["partition"]["default_zoom_level"]["x"]
    assert math.isclose(level, zoom_level(125))
    assert math.isclose(1.2**level, 1.25)


def test_write_default_zoom_creates_preferences_for_a_new_profile(tmp_path: Path) -> None:
    folder = tmp_path / "new-profile"
    write_default_zoom(folder, 100)
    # 100 % is Chrome's own default: nothing needs writing.
    assert not (folder / "Default" / "Preferences").exists()
    write_default_zoom(folder, 80)
    kept = json.loads((folder / "Default" / "Preferences").read_text(encoding="utf-8"))
    assert math.isclose(kept["partition"]["default_zoom_level"]["x"], zoom_level(80))


def test_a_broken_state_file_means_default(tmp_path: Path) -> None:
    (tmp_path / "browser-profiles.json").write_text("{not json", encoding="utf-8")
    assert _store(tmp_path).in_use() == "default"


def test_incognito_is_emptied_before_start_and_after_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 556: Incognito keeps nothing across a start or a close, and the
    profile's zoom is in its preferences before Chrome reads them."""
    folder = tmp_path / "chrome-incognito"
    (folder / "Default").mkdir(parents=True)
    (folder / "Default" / "Cookies").write_text("from last time", encoding="utf-8")
    seen: dict[str, object] = {}

    class _Page:
        def on(self, event: str, handler: object) -> None:
            assert event == "crash"

        def is_closed(self) -> bool:
            return False

    class _Context:
        browser = None

        def __init__(self) -> None:
            self.pages = [cast(Page, _Page())]

        async def close(self) -> None:
            # Chrome writes what the sites kept before it goes.
            (folder / "Default" / "Cookies").write_text("this run", encoding="utf-8")

    class _Playwright:
        async def stop(self) -> None:
            return None

    async def fake_launch(config: BrowserConfig) -> tuple[Playwright, BrowserContext]:
        seen["cookies_at_start"] = (folder / "Default" / "Cookies").exists()
        preferences = json.loads((folder / "Default" / "Preferences").read_text(encoding="utf-8"))
        seen["zoom_at_start"] = preferences["partition"]["default_zoom_level"]["x"]
        return cast(Playwright, _Playwright()), cast(BrowserContext, _Context())

    monkeypatch.setattr(session_lifecycle_module, "launch_context", fake_launch)
    session = ChromeSession(
        BrowserConfig(
            profile_dir=folder,
            runs_dir=tmp_path / "runs",
            zoom_percent=125,
            incognito=True,
        )
    )

    async def run() -> None:
        await session.start()
        await session.close()

    asyncio.run(run())
    assert seen["cookies_at_start"] is False
    assert math.isclose(cast(float, seen["zoom_at_start"]), zoom_level(125))
    assert not folder.exists()
