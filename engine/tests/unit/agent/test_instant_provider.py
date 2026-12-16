"""Task 691 slice (b) rules around the instant provider.

Steering never joins an instant run (the second message starts its
own run), a whole-app chord resolves only against the same run's look,
the ``instant_commands`` setting defaults on and parses as 1/0, and a
marked instant run is never resumable.
"""

import asyncio
from pathlib import Path
from time import monotonic
from unittest.mock import Mock

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.registry import ToolRegistry
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopError, DesktopService, Snapshot
from maxd.desktop.view import AxNode
from maxd.settings import BadValue, Settings, check_value
from maxd.store import ConversationStore, RunStore
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message
from maxd.store.run_resume import load_cut_off, resumable_context_ids


def test_steering_note_is_none_for_instant_and_second_message_keeps_its_run(
    tmp_path: Path,
) -> None:
    path = tmp_path / "max.db"
    chat = ConversationStore(path).create_conversation("chat")
    first = accept_chat_message(path, chat.id, "open Safari", "claude-subscription", None, ())
    second = accept_chat_message(path, chat.id, "and then mail", "claude-subscription", None, ())
    assert first is not None and second is not None
    running = claim_next_chat_message(path, chat.id)
    assert running is not None and running.id == first
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    mcp = LocalMcp(browser, ToolRegistry(()), RunTokens(), steering_database=path)
    run = RunContext(first, "full_auto", None, chat.id, ConversationTaint(False), instant=True)
    assert asyncio.run(mcp._steering_note(run)) is None  # pyright: ignore[reportPrivateUsage]
    # Not claimed into the instant run: it stays queued for its own run.
    queued = RunStore(path).get_run(second)
    assert queued is not None
    assert queued.status == "queued" and queued.steered_into is None


def test_chord_resolves_only_against_the_same_runs_look() -> None:
    async def scenario() -> None:
        driver = Mock()
        driver.read.side_effect = [
            Snapshot("com.example.B", 1, AxNode("AXWindow", 1), False),
            Snapshot("com.example.C", 2, AxNode("AXWindow", 2), False),
        ]
        service = DesktopService(driver, monotonic)
        try:
            await service.look("com.example.B", "run-a", str)
            step = Step(action="key_combo", key="ctrl+tab")
            # Run Z never looked: B (run A's snapshot) is never its target.
            with pytest.raises(DesktopError, match="current run"):
                service.resolve(step, "run-z")
            await service.look(None, "run-z", str)
            assert service.resolve(step, "run-z").app == "com.example.C"
        finally:
            await service.close()

    asyncio.run(scenario())


def test_instant_commands_setting_defaults_on_and_is_one_or_zero(tmp_path: Path) -> None:
    assert Settings(data_dir=tmp_path).instant_commands is True
    assert check_value("instant_commands", 0) == 0
    assert check_value("instant_commands", "1") == 1
    with pytest.raises(BadValue):
        check_value("instant_commands", True)
    settings = Settings.from_env({"MAX_DATA_DIR": str(tmp_path), "MAX_INSTANT_COMMANDS": "0"})
    assert settings.instant_commands is False


def test_marked_instant_run_is_not_resumable(tmp_path: Path) -> None:
    path = tmp_path / "max.db"
    chat = ConversationStore(path).create_conversation("chat")
    run_id = accept_chat_message(path, chat.id, "open Safari", "claude-subscription", None, ())
    assert run_id is not None
    store = RunStore(path)
    store.mark_instant(run_id)
    assert resumable_context_ids(path, [run_id]) == set()
    cut_off = load_cut_off(path, run_id)
    assert cut_off is not None and cut_off.eligible is False
