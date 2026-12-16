"""Lifecycle guarantees for the owner-only lesson tab (review-475)."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from playwright.async_api import CDPSession, Page
from playwright.async_api import Error as PlaywrightError

from maxd.api.browser_teach import _perform  # pyright: ignore[reportPrivateUsage]
from maxd.browser.replay_recipe import ReplayStep
from maxd.browser.replay_store import RecipeStore
from maxd.browser.service import BrowserServiceClosed
from maxd.browser.teach_recording import TeachDraft, TeachIssue
from maxd.browser.teach_service import LESSON_SECONDS, TeachService, _Lesson  # pyright: ignore[reportPrivateUsage]
from maxd.browser.teach_tab import TeachTab


def _opener() -> tuple[Mock, AsyncMock, AsyncMock]:
    page = Mock(spec=Page)
    page.is_closed.return_value = False
    page.main_frame.url = "about:blank"
    page.frames = [page.main_frame]
    cdp = AsyncMock(spec=CDPSession)
    cdp.send.return_value = {"frameTree": {"frame": {"id": "test"}}, "identifier": "test"}
    return page, cdp, AsyncMock(return_value=(page, cdp))


def test_stale_arm_ends_lesson_instead_of_waiting_for_an_uninstalled_observer() -> None:
    """review-475 D6: a stale scheduled arm must not leave recording active."""

    async def scenario() -> None:
        page, cdp, _ = _opener()
        draft = TeachDraft()
        tab = TeachTab(page, cdp, draft, lambda: None, frozenset())
        await tab._arm(1, "https://example.test/work")  # pyright: ignore[reportPrivateUsage]
        assert draft.issue is TeachIssue.INTERRUPTED

    asyncio.run(scenario())


def test_failed_start_closes_the_new_tab(tmp_path: Path) -> None:
    """review-475 D7: failed observer startup leaves neither a lesson nor its tab."""

    async def scenario() -> None:
        page, cdp, opener = _opener()
        cdp.send.side_effect = PlaywrightError("fixture failed")
        service = TeachService(opener, RecipeStore(tmp_path), frozenset(), LESSON_SECONDS)
        with pytest.raises(HTTPException) as unavailable:
            await _perform(service.start())
        assert unavailable.value.status_code == 503
        page.close.assert_awaited_once()
        assert service.state().phase is None

    asyncio.run(scenario())


def test_cannot_start_after_close(tmp_path: Path) -> None:
    """review-475 D7: shutdown stops future lessons as well as current ones."""

    async def scenario() -> None:
        _, _, opener = _opener()
        service = TeachService(opener, RecipeStore(tmp_path), frozenset(), LESSON_SECONDS)
        await service.close()
        with pytest.raises(HTTPException) as unavailable:
            await _perform(service.start())
        assert unavailable.value.status_code == 503
        opener.assert_not_awaited()

    asyncio.run(scenario())


def test_closed_browser_returns_service_unavailable(tmp_path: Path) -> None:
    """review-475 D7: the browser's closed state is a typed 503."""

    async def scenario() -> None:
        _, _, opener = _opener()
        opener.side_effect = BrowserServiceClosed("Max browser service is closed")
        service = TeachService(opener, RecipeStore(tmp_path), frozenset(), LESSON_SECONDS)
        with pytest.raises(HTTPException) as unavailable:
            await _perform(service.start())
        assert unavailable.value.status_code == 503
        assert service.state().phase is None

    asyncio.run(scenario())


def test_store_validation_error_preserves_lesson_for_review() -> None:
    """review-475 D7: a refused save is a typed 422, not an internal error."""

    async def scenario() -> None:
        _, _, opener = _opener()
        store = Mock(spec=RecipeStore)
        store.create.side_effect = ValueError("fixture-specific storage detail")
        service = TeachService(opener, store, frozenset(), LESSON_SECONDS)
        draft = TeachDraft()
        address = "https://example.test/work"
        draft.opened(address)
        draft.observed(address, address, ReplayStep(action="click", target="d" * 64))
        draft.stop()
        service._active = _Lesson("fixture", draft)  # pyright: ignore[reportPrivateUsage]
        with pytest.raises(HTTPException) as invalid:
            await _perform(service.save("fixture", "example"))
        assert invalid.value.status_code == 422
        assert invalid.value.detail == "This browser lesson could not be saved."
        assert service.state().lesson_id == "fixture"

    asyncio.run(scenario())


def test_unexpected_start_error_is_not_mislabeled_as_closed_browser(tmp_path: Path) -> None:
    """review-475-r2 N2: do not turn an unrelated startup bug into a 503."""

    async def scenario() -> None:
        _, _, opener = _opener()
        opener.side_effect = RuntimeError("unrelated fixture error")
        service = TeachService(opener, RecipeStore(tmp_path), frozenset(), LESSON_SECONDS)
        with pytest.raises(RuntimeError, match="unrelated fixture error"):
            await _perform(service.start())
        assert service.state().phase is None

    asyncio.run(scenario())


def test_tab_open_reports_a_lesson_tab_for_profile_work(tmp_path: Path) -> None:
    """PR #418 security review: the Chrome import and sign-in window closed
    Chrome under an open lesson tab; ``tab_open`` is what they now refuse on."""

    async def scenario() -> None:
        _, _, opener = _opener()
        service = TeachService(opener, RecipeStore(tmp_path), frozenset(), LESSON_SECONDS)
        assert not service.tab_open()
        lesson = _Lesson("lesson", TeachDraft(), tab=Mock(spec=TeachTab))
        service._active = lesson  # pyright: ignore[reportPrivateUsage]
        assert service.tab_open()
        lesson.tab = None  # stopped: the draft is in review, the tab is gone
        assert not service.tab_open()
        async with service._lock:  # pyright: ignore[reportPrivateUsage]
            assert service.tab_open()

    asyncio.run(scenario())
