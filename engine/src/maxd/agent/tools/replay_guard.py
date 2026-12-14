"""Internal replay arguments, never part of the model's browser_act schema."""

from contextvars import ContextVar

from maxd.browser.replay_recipe import ReplayBatch

#: Only the replay runner sets this. The ordinary act handler still plans and
#: gates every target; the extra binding narrows it to the recorded page.
REPLAY_BATCH: ContextVar[ReplayBatch | None] = ContextVar("max_replay_batch", default=None)
