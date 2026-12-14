"""A rejected or interrupted browser action cannot leave a replayable prefix (Task 550)."""

from maxd.browser.replay_locator import Locator, locator_key
from maxd.browser.replay_recipe import ReplayAddress, ReplayBatch, ReplayStep
from maxd.browser.replay_trail import ReplayTrail

_PAGE = ReplayAddress(origin="https://example.test", path="/form")
_NEXT = ReplayAddress(origin="https://example.test", path="/thanks")
_STEP = ReplayStep(action="click", target=locator_key(Locator("button", "Continue", ())))
_BATCH = ReplayBatch(before=_PAGE, after=_NEXT, steps=(_STEP,))


def test_trail_keeps_only_the_current_successful_chain() -> None:
    trail = ReplayTrail()
    trail.remember("chat", "run1", _BATCH)
    assert trail.latest("chat") is not None
    assert trail.latest("other") is None
    trail.invalidate("chat", "run1")
    assert trail.latest("chat") is None
    trail.remember("chat", "run1", _BATCH)
    assert trail.latest("chat") is None
    trail.remember("chat", "run2", _BATCH)
    assert trail.latest("chat") is not None


def test_discontinuous_path_invalidates_the_chain() -> None:
    trail = ReplayTrail()
    trail.remember("chat", "run1", _BATCH)
    trail.remember("chat", "run1", _BATCH)
    assert trail.latest("chat") is None
