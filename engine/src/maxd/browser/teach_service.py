"""Owner-only lesson lifetime and explicit publication to the existing recipe store."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

from playwright.async_api import CDPSession, Page

from maxd.browser.driver.read import close_pages
from maxd.browser.replay_store import RecipeStore
from maxd.browser.service import BrowserErasing, BrowserServiceClosed
from maxd.browser.teach_recording import TeachDraft, TeachIssue, TeachPhase
from maxd.browser.teach_tab import TeachTab
from maxd.response_model import ResponseModel

LESSON_SECONDS = 600
_FAILED_TAB_CLOSE_SECONDS = 2
_LOG = logging.getLogger(__name__)


class TeachState(ResponseModel):
    phase: TeachPhase | None = None
    lesson_id: str | None = None
    steps: int = 0
    issue: TeachIssue | None = None
    review: tuple[Literal["click", "type", "scroll"], ...] = ()


class TeachConflict(ValueError):
    """The owner action no longer matches the state shown in the app."""


class TeachUnavailable(RuntimeError):
    """The browser or lesson service can no longer start a lesson."""


class TeachErasing(TeachUnavailable):
    """The owner's erase runs; no lesson opens Chrome (recheck-386-r2)."""


class TeachInvalidRecipe(ValueError):
    """The recipe store refused the lesson data."""


@dataclass(slots=True)
class _Lesson:
    id: str
    draft: TeachDraft
    tab: TeachTab | None = None
    timeout: asyncio.Task[None] | None = None
    retiring: asyncio.Task[None] | None = None


class TeachService:
    def __init__(
        self,
        open_tab: Callable[[], Awaitable[tuple[Page, CDPSession]]],
        recipes: RecipeStore,
        engine_ports: frozenset[int],
        seconds: float,
    ) -> None:
        self._open_tab = open_tab
        self._recipes = recipes
        self._seconds = seconds
        self._engine_ports = engine_ports
        self._active: _Lesson | None = None
        self._lock = asyncio.Lock()
        self._closed = False

    def state(self) -> TeachState:
        active = self._active
        if active is None:
            return TeachState()
        draft = active.draft
        return TeachState(
            phase=draft.phase,
            lesson_id=active.id,
            steps=draft.step_count,
            issue=draft.issue,
            review=draft.review_steps,
        )

    def tab_open(self) -> bool:
        """Whether a lesson tab is open, or a lesson call may be opening or
        closing one right now: profile work refuses then rather than close
        Chrome under the lesson (PR #418 review)."""
        active = self._active
        return self._lock.locked() or (active is not None and active.tab is not None)

    def _selected(self, lesson_id: str) -> _Lesson:
        active = self._active
        if active is None or active.id != lesson_id:
            raise TeachConflict("This lesson is no longer current.")
        return active

    async def start(self) -> TeachState:
        async with self._lock:
            if self._closed:
                raise TeachUnavailable
            if self._active is not None:
                raise TeachConflict("Finish or discard the current lesson first.")
            async with asyncio.timeout(15):
                try:
                    page, cdp = await self._open_tab()
                except BrowserErasing as error:
                    raise TeachErasing from error
                except BrowserServiceClosed as error:
                    raise TeachUnavailable from error
                active = _Lesson(uuid4().hex, TeachDraft())
                active.tab = TeachTab(
                    page, cdp, active.draft, lambda: self._changed(active), self._engine_ports
                )
                self._active = active
                try:
                    await active.tab.start()
                    await page.bring_to_front()
                except BaseException:
                    try:
                        await self._clear(active)
                    finally:
                        try:
                            async with asyncio.timeout(_FAILED_TAB_CLOSE_SECONDS):
                                await close_pages((page,))
                        except TimeoutError:
                            _LOG.warning("teach_failed_tab_close_timeout")
                    raise
            active.timeout = asyncio.create_task(self._expire(active))
            return self.state()

    def _changed(self, active: _Lesson) -> None:
        if active.draft.phase is TeachPhase.UNSUPPORTED and active.retiring is None:
            active.retiring = asyncio.create_task(self._retire(active))

    async def _retire(self, active: _Lesson) -> None:
        async with self._lock:
            if self._active is active:
                await self._detach(active)

    async def _detach(self, active: _Lesson) -> None:
        tab, active.tab = active.tab, None
        if tab is not None:
            await tab.close()

    async def stop(self, lesson_id: str) -> TeachState:
        async with self._lock:
            active = self._selected(lesson_id)
            tab, active.tab = active.tab, None
            if tab is not None:
                await tab.finish()
            active.draft.stop()
            return self.state()

    async def discard(self, lesson_id: str) -> TeachState:
        async with self._lock:
            await self._clear(self._selected(lesson_id))
            return self.state()

    async def save(self, lesson_id: str, name: str) -> TeachState:
        async with self._lock:
            active = self._selected(lesson_id)
            recipe = active.draft.recipe
            if recipe is None or active.draft.phase is not TeachPhase.REVIEW:
                raise TeachConflict("Stop and review a supported lesson before saving.")
            try:
                created = await asyncio.to_thread(self._recipes.create, name, recipe)
            except ValueError as error:
                raise TeachInvalidRecipe from error
            if not created:
                raise TeachConflict("A browser action with that name already exists.")
            await self._clear(active)
            return self.state()

    async def _expire(self, active: _Lesson) -> None:
        await asyncio.sleep(self._seconds)
        async with self._lock:
            if active is self._active:
                await self._clear(active)

    async def _clear(self, active: _Lesson) -> None:
        self._active = None
        for task in (active.timeout, active.retiring):
            if task is not None and task is not asyncio.current_task():
                task.cancel()
        await self._detach(active)

    async def end_lesson(self) -> None:
        """Drop the lesson in progress, if any, and stay open for the next one
        (the owner erase: a draft holds what the owner did in the tab)."""
        async with self._lock:
            if self._active is not None:
                await self._clear(self._active)

    async def close(self) -> None:
        async with self._lock:
            self._closed = True
            if self._active is not None:
                await self._clear(self._active)
