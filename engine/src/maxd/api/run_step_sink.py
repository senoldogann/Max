"""Where a run's tool steps are persisted as they finish.

Split from :mod:`maxd.api.run_execute` (the 400-line limit, task 478).
"""

import logging
from collections.abc import Callable
from pathlib import Path

from maxd.step_refused import StepRefused
from maxd.store import RunStore
from maxd.tool_steps import ToolStepEvent

logger = logging.getLogger("maxd.api.run_execute")


def step_sink(database_path: Path, run_id: str) -> Callable[[ToolStepEvent | StepRefused], None]:
    """Persist a run's tool steps as they finish, in call order, and the
    refusals dispatch makes before a handler runs (task 547).

    The write is synchronous, like the approval store's: a step lands
    before the tool result returns to the model, so it can never race
    the terminal event and be dropped after it. A store failure is
    logged and never fails the call the step accounts for.
    """
    store = RunStore(database_path)

    def record(step: ToolStepEvent | StepRefused) -> None:
        try:
            store.append_event(run_id, step)
        except Exception as error:
            logger.warning(
                "tool_step_persist_failed",
                extra={"run_id": run_id, "error": type(error).__name__},
            )

    return record
