"""The launcher's running tasks, and how a run ends in the store."""

import inspect

from maxd.api.run_launch import RunLauncher
from maxd.store import RunStore


def test_the_launcher_publishes_its_running_tasks_read_only() -> None:
    # One map is the only place a task lives, so nothing outside the launcher
    # can add or remove one: the accessor hands out a view with no setter.
    accessor = inspect.getattr_static(RunLauncher, "tasks")
    assert isinstance(accessor, property)
    assert accessor.fset is None
    assert accessor.fdel is None


def test_the_store_has_no_writer_that_sets_a_terminal_status_alone() -> None:
    # A terminal status without its terminal event leaves a stream reader with
    # a status and no frame, so no store method may write one.
    assert not hasattr(RunStore, "finish_run")
