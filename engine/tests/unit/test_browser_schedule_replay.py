"""Schedules need two matching completed runs and an unchanged config (Task 550)."""

from maxd.browser.replay_locator import Locator, locator_key
from maxd.browser.replay_recipe import ReplayAddress, ReplayBatch, ReplayRecipe, ReplayStep
from maxd.browser.schedule_replay import observed, ready, schedule_fingerprint
from maxd.schedules.models import ScheduleSpec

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
_SPEC = ScheduleSpec(prompt="Review the updates", kind="cron", cron="0 9 * * *")


def test_two_distinct_matching_successes_are_required() -> None:
    config = schedule_fingerprint(_SPEC)
    first = observed(None, config, "run1", _RECIPE)
    assert ready(first, config) is None
    assert ready(observed(first, config, "run1", _RECIPE), config) is None
    both = observed(first, config, "run2", _RECIPE)
    assert ready(both, config) == _RECIPE
    for changed in (
        _SPEC.model_copy(update={"prompt": "Do something else"}),
        _SPEC.model_copy(update={"approval_mode": "full_auto"}),
        _SPEC.model_copy(update={"timezone": "Europe/Helsinki"}),
        _SPEC.model_copy(update={"goal_id": "another-goal"}),
    ):
        assert ready(both, schedule_fingerprint(changed)) is None


def test_a_different_sequence_starts_learning_again() -> None:
    same = schedule_fingerprint(_SPEC)
    first = observed(None, same, "run1", _RECIPE)
    updated = ReplayRecipe(
        batches=(
            ReplayBatch(
                before=_PAGE,
                after=_PAGE,
                steps=(
                    ReplayStep(
                        action="click", target=locator_key(Locator("button", "Previous", ()))
                    ),
                ),
            ),
        )
    )
    assert ready(observed(first, same, "run2", updated), same) is None
