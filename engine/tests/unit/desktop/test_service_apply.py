"""Direct checks on desktop step preparation and execution in service_apply (task 950)."""

import asyncio
from collections.abc import Callable
from typing import cast

import pytest

from maxd.action_identity import ActionIdentity
from maxd.desktop.input import Step
from maxd.desktop.service_apply import StepRunner, checked_snapshot, prepare_control
from maxd.desktop.types import DesktopError, Driver, PreparedControl, Snapshot, StepOutcome, Target
from maxd.desktop.view import AxNode, ViewNode

_ROOT = AxNode("AXWindow", 1, children=(AxNode("AXButton", 2, title="Send"),))
_SNAPSHOT = Snapshot("com.fixture.App", 42, _ROOT, False)
_NODE = ViewNode(1, 2, "AXButton", "", "Send", "", None, True, False, 1, ())
_APPROVED = ActionIdentity("com.fixture.App", "AXButton", "Send", ())
_CHANGED = ActionIdentity("com.fixture.App", "AXButton", "Delete", ())


async def _now[T](work: Callable[[], T]) -> T:
    return work()


class _PlainDriver:
    def __init__(self, identity: ActionIdentity) -> None:
        self.identity = identity
        self.tainted: list[bool] = []

    def read(self, app: str | None) -> Snapshot:
        return _SNAPSHOT

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        self.tainted.append(snapshot.tainted_input)
        return PreparedControl(self.identity, lambda: "Path: ax")


def _runner(driver: _PlainDriver, events: list[str]) -> StepRunner:
    return StepRunner(
        _now,
        cast(Driver, driver),
        lambda: events.append("inv"),
        lambda: events.append("clear"),
    )


def test_prepare_control_refuses_drag_without_drag_driver() -> None:
    driver = cast(Driver, _PlainDriver(_APPROVED))
    drag = Step(action="drag", ref="a1", to_ref="a2")
    with pytest.raises(DesktopError, match="does not support a drag"):
        prepare_control(driver, _SNAPSHOT, _NODE, _NODE, drag, lambda: True)
    assert checked_snapshot(driver, _SNAPSHOT, lambda: True) is _SNAPSHOT


def test_step_runner_clears_expandable_on_act_and_invalidates_on_mismatch() -> None:
    events: list[str] = []
    target = Target("com.fixture.App", "click", _NODE, _SNAPSHOT, 3, None)
    step = Step(action="click", ref="a1")
    driver = _PlainDriver(_APPROVED)
    outcome = asyncio.run(_runner(driver, events).apply(3, target, step, None, tainted=True))
    assert outcome == StepOutcome(path_note="Path: ax")
    assert (driver.tainted, events) == ([True], ["clear"])
    with pytest.raises(DesktopError, match="changed while waiting"):
        asyncio.run(_runner(_PlainDriver(_CHANGED), events).apply(3, target, step, None))
    assert events == ["clear", "inv"]
