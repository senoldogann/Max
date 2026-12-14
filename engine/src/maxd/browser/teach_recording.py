"""A short, memory-only owner lesson, reduced to the existing replay format."""

import re
from enum import StrEnum
from typing import Literal

from pydantic import ValidationError

from maxd.browser.replay_recipe import (
    MAX_BATCHES,
    ReplayAddress,
    ReplayBatch,
    ReplayRecipe,
    ReplayStep,
)

_PLAIN_SEGMENT = re.compile(r"[a-z][a-z-]{0,15}", re.ASCII)
_PRIVATE_SEGMENTS = frozenset(
    {
        "account",
        "auth",
        "callback",
        "checkout",
        "invite",
        "login",
        "oauth",
        "payment",
        "reset",
        "session",
        "share",
        "signin",
        "token",
        "verify",
    }
)


class TeachPhase(StrEnum):
    RECORDING = "recording"
    REVIEW = "review"
    UNSUPPORTED = "unsupported"


class TeachIssue(StrEnum):
    ADDRESS = "address"
    SENSITIVE = "sensitive"
    UPLOAD = "upload"
    POPUP = "popup"
    FRAME = "frame"
    AMBIGUOUS = "ambiguous"
    LIMIT = "limit"
    EMPTY = "empty"
    INTERRUPTED = "interrupted"


def teach_address(url: str) -> ReplayAddress | None:
    """Accept only a plainly named page; never normalize an opaque URL into a recipe."""
    address = ReplayAddress.from_url(url)
    if address is None:
        return None
    segments = address.path.strip("/").split("/") if address.path != "/" else []
    if any(
        segment in _PRIVATE_SEGMENTS or not _PLAIN_SEGMENT.fullmatch(segment)
        for segment in segments
    ):
        return None
    return address


class TeachDraft:
    """Reduce verified events to a reviewable recipe; any unknown change fails closed."""

    def __init__(self) -> None:
        self.phase = TeachPhase.RECORDING
        self.issue: TeachIssue | None = None
        self._page: ReplayAddress | None = None
        self._batches: list[ReplayBatch] = []
        self._recipe: ReplayRecipe | None = None

    @property
    def recipe(self) -> ReplayRecipe | None:
        return self._recipe

    @property
    def step_count(self) -> int:
        return len(self._batches)

    @property
    def review_steps(self) -> tuple[Literal["click", "type", "scroll"], ...]:
        """Only neutral activity kinds, never targets or their digests."""
        recipe = self._recipe
        if recipe is None:
            return ()
        return tuple(step.action for batch in recipe.batches for step in batch.steps)

    def opened(self, url: str) -> None:
        """Bind the first page; later page changes must belong to a verified action."""
        if self.phase is not TeachPhase.RECORDING:
            return
        address = teach_address(url)
        if address is None or (self._page is not None and address != self._page):
            self.unsupported(TeachIssue.ADDRESS)
        else:
            self._page = address

    def observed(self, before: str, after: str, step: ReplayStep) -> None:
        """Accept only an exact observed target, with no supplied input or schedule binding."""
        if self.phase is not TeachPhase.RECORDING:
            return
        start, end = teach_address(before), teach_address(after)
        if start is None or end is None or start != self._page or start.origin != end.origin:
            self.unsupported(TeachIssue.ADDRESS)
        elif step.goal_span is not None:
            self.unsupported(TeachIssue.SENSITIVE)
        elif step.action != "click":
            self.unsupported(TeachIssue.AMBIGUOUS)
        elif len(self._batches) >= MAX_BATCHES:
            self.unsupported(TeachIssue.LIMIT)
        else:
            self._batches.append(ReplayBatch(before=start, after=end, steps=(step,)))
            self._page = end

    def unsupported(self, issue: TeachIssue) -> None:
        if self.phase is TeachPhase.RECORDING:
            self.phase = TeachPhase.UNSUPPORTED
            self.issue = issue
            self._page = None
            self._batches.clear()

    def stop(self) -> None:
        """Stop before preview; the owner still has to save explicitly."""
        if self.phase is not TeachPhase.RECORDING:
            return
        if not self._batches:
            self.unsupported(TeachIssue.EMPTY)
            return
        try:
            self._recipe = ReplayRecipe(batches=tuple(self._batches))
        except ValidationError:
            self.unsupported(TeachIssue.AMBIGUOUS)
        else:
            self.phase = TeachPhase.REVIEW
            self._page = None
