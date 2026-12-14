"""Browser recipe saves are private and cannot silently replace a saved action (Task 550)."""

from pathlib import Path

import pytest

from maxd.browser.replay_locator import Locator, locator_key
from maxd.browser.replay_recipe import ReplayAddress, ReplayBatch, ReplayRecipe, ReplayStep
from maxd.browser.replay_store import RecipeStore

_PAGE = ReplayAddress(origin="https://example.test", path="/")
_RECIPE = ReplayRecipe(
    batches=(
        ReplayBatch(
            before=_PAGE,
            after=_PAGE,
            steps=(ReplayStep(action="click", target=locator_key(Locator("button", "Next", ()))),),
        ),
    )
)


def test_save_is_create_only_and_private(tmp_path: Path) -> None:
    store = RecipeStore(tmp_path / "recipes")
    assert store.load("routine") is None
    assert store.create("routine", _RECIPE)
    assert not store.create("routine", _RECIPE)
    assert store.load("routine") == _RECIPE
    path = tmp_path / "recipes" / "routine.json"
    assert path.stat().st_mode & 0o777 == 0o600


def test_bad_names_or_symlinks_are_not_followed(tmp_path: Path) -> None:
    store = RecipeStore(tmp_path)
    with pytest.raises(ValueError):
        store.load("../other")
    outside = tmp_path / "other.json"
    outside.write_text(_RECIPE.model_dump_json())
    (tmp_path / "routine.json").symlink_to(outside)
    with pytest.raises(OSError):
        store.load("routine")
