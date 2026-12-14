"""Keep a bounded, process-local trail, replacing refs with locators before saving."""

from collections import OrderedDict
from dataclasses import dataclass

from pydantic import ValidationError

from maxd.browser.replay_recipe import MAX_BATCHES, ReplayBatch, ReplayRecipe

_MAX_SCOPES = 32


@dataclass(frozen=True, slots=True)
class Trail:
    run_id: str
    batches: tuple[ReplayBatch, ...] | None

    def recipe(self) -> ReplayRecipe | None:
        try:
            return ReplayRecipe(batches=self.batches) if self.batches else None
        except ValidationError:
            return None


class ReplayTrail:
    """A failed, unsupported or disrupted action poisons the run's trail."""

    def __init__(self) -> None:
        self._trails: OrderedDict[str, Trail] = OrderedDict()

    def _set(self, scope: str, trail: Trail) -> None:
        self._trails[scope] = trail
        self._trails.move_to_end(scope)
        if len(self._trails) > _MAX_SCOPES:
            self._trails.popitem(last=False)

    def invalidate(self, scope: str, run_id: str) -> None:
        self._set(scope, Trail(run_id, None))

    def remember(self, scope: str, run_id: str, batch: ReplayBatch) -> None:
        current = self._trails.get(scope)
        if current is None or current.run_id != run_id:
            self._set(scope, Trail(run_id, (batch,)))
            return
        steps = current.batches
        if steps is None:
            return
        if len(steps) >= MAX_BATCHES or steps[-1].after != batch.before:
            self.invalidate(scope, run_id)
            return
        self._set(scope, Trail(run_id, (*steps, batch)))

    def latest(self, scope: str) -> Trail | None:
        current = self._trails.get(scope)
        return current if current is not None and current.batches else None
