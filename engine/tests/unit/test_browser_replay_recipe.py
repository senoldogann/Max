"""Browser playback persists a narrow same-origin recipe, not raw input (Task 550)."""

import pytest
from pydantic import ValidationError

from maxd.api.run_execute import keep_event
from maxd.browser.replay_recipe import ReplayAddress, ReplayBatch, ReplayRecipe, ReplayStep
from maxd.providers.base import ToolCall

_TARGET = "a" * 64


def test_recipe_requires_one_origin_and_an_unambiguous_named_target() -> None:
    address = ReplayAddress.from_url("https://example.test:8443/contact")
    assert address is not None
    assert address.url == "https://example.test:8443/contact"
    assert address != ReplayAddress.from_url("https://example.test/contact")
    assert address != ReplayAddress.from_url("http://example.test:8443/contact")
    with pytest.raises(ValidationError):
        ReplayRecipe(
            batches=(
                ReplayBatch(
                    before=address,
                    after=ReplayAddress(origin="https://else.test", path="/"),
                    steps=(ReplayStep.model_validate({"action": "click", "target": _TARGET}),),
                ),
            )
        )


@pytest.mark.parametrize("suffix", ["?token=something", "#digest", "/../admin", "/%2e%2e/admin"])
def test_query_fragment_or_normalized_path_is_not_recorded(suffix: str) -> None:
    assert ReplayAddress.from_url("https://example.test/contact" + suffix) is None


def test_rejects_raw_input_selector_or_ref() -> None:
    for extras in ({"text": "never keep this"}, {"ref": "e1"}, {"selector": "#pay"}):
        with pytest.raises(ValidationError):
            ReplayStep.model_validate({"action": "click", "target": _TARGET, **extras})


def test_journal_keeps_replay_action_but_not_its_runtime_values() -> None:
    replay = ToolCall("local-fixture", "browser_action_run", '{"values":{"field":"hello"}}')
    assert keep_event(replay) == ToolCall("local-fixture", "browser_action_run")
