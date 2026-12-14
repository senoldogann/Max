"""A desktop driver double whose first applied step stops the run.

Moved out of ``tests/integration/test_run_lifecycle.py`` (task 323), which
the open step's additions had pushed over the 400-line file limit.
"""

from collections.abc import Callable

from maxd.action_identity import ActionIdentity
from maxd.desktop.input import Step
from maxd.desktop.service import PreparedControl, ResolvedApp, Snapshot
from maxd.desktop.view import AxNode


class StoppingDriver:
    """One Save button; the first applied step stops the run, as Stop would."""

    def __init__(self, stop: Callable[[], None]) -> None:
        self.applied: list[str] = []
        self._stop = stop

    def identify(self, app: str | None) -> str:
        return "test.editor"

    def window_key(self, app: str | None) -> int | None:
        return 42

    def resolve_open(self, app: str) -> ResolvedApp:
        return ResolvedApp(app, app)

    def read(self, app: str | None) -> Snapshot:
        return Snapshot("test.editor", 2, AxNode("AXButton", 42, title="Save"), False)

    def focus(self, app: str) -> str:
        self.applied.append("focus")
        return app

    def open(self, app: str, live: Callable[[], bool]) -> str:
        self.applied.append("open")
        return app

    def restore_focus(self) -> str | None:
        self.applied.append("restore_focus")
        return None

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no menu or key_combo step in this test")

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        def act() -> None:
            self.applied.append(step.action)
            self._stop()

        return PreparedControl(ActionIdentity("test.editor", "AXButton", "Save", ()), act)
