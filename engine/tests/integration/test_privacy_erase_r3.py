"""Erase follow-ups from recheck-386-r3 (task 640).

Each test reproduces one finding of recheck-386-r3 and fails before its fix.
Every test builds ``Settings(data_dir=tmp_path)`` under ``tmp_path``; nothing
here can touch the owner's install.
"""

import asyncio
import json
import sqlite3
import threading
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maxd.agent.tools.shell import ShellTools
from maxd.api import create_app, run_launch
from maxd.api import privacy as privacy_module
from maxd.api.app import _create_app  # pyright: ignore[reportPrivateUsage]
from maxd.api.not_started import ERASE_IN_PROGRESS
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.ideas.models import parse_ideas
from maxd.ideas.store import IdeaStore
from maxd.memory import DEFAULT_TEMPLATES_DIR
from maxd.privacy import erase as erase_module
from maxd.providers.base import Done, Error, Provider, TextDelta
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.chat_queue import accept_chat_message
from maxd.store.local_token import ensure_local_token
from support.hook_fixture import FakeHookSecrets
from support.run_resume import TurnProvider
from support.run_stop import HeldProvider, stop_launcher, stop_limits, stop_settings
from support.waits import HANG_GUARD_SECONDS

_ERASE = {"confirm": "erase"}
_BATCH = [
    {"kind": "chat", "title": "zqCHATzq", "why": "w", "prompt": "Chat prompt"},
    {
        "kind": "schedule",
        "title": "zqSCHEDzq",
        "why": "w",
        "prompt": "Schedule prompt",
        "cron": "0 9 * * 1",
    },
    {"kind": "chat", "title": "zqTHIRDzq", "why": "w", "prompt": "Third prompt"},
]


class _FakeShell:
    """Records the events of killing background shell jobs."""

    def __init__(self) -> None:
        self.killed: list[str] = []
        self.events: list[str] = []

    async def kill_chat_jobs(self, conversation_id: str) -> None:
        self.killed.append(conversation_id)

    async def kill_all_jobs(self) -> None:
        self.events.append("kill_all")


class _FailingEnds:
    """Both end writes raise a store error for the named runs."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.run_ids: set[str] = set()
        original = RunStore.try_end_run
        original_queued = RunStore.try_end_queued_run

        def failing(store: RunStore, run_id: str, event: Error) -> bool:
            if run_id in self.run_ids:
                raise sqlite3.OperationalError("disk I/O error")
            return original(store, run_id, event)

        def failing_queued(store: RunStore, run_id: str, event: Error) -> bool:
            if run_id in self.run_ids:
                raise sqlite3.OperationalError("disk I/O error")
            return original_queued(store, run_id, event)

        monkeypatch.setattr(RunStore, "try_end_run", failing)
        monkeypatch.setattr(RunStore, "try_end_queued_run", failing_queued)


def _app(
    tmp_path: Path,
    *,
    shell: _FakeShell | None = None,
    provider: Provider | None = None,
) -> tuple[FastAPI, Settings, dict[str, str]]:
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
    app = _create_app(
        settings,
        provider,
        browser,
        None,
        None,
        None,
        shell_tools=cast(ShellTools | None, shell),
        hook_secrets=FakeHookSecrets(),
    )
    file = ensure_local_token(DeviceTokenStore(settings.database_path), settings.data_dir)
    token = file.read_text(encoding="utf-8").strip()
    return app, settings, {"X-Max-API": "3", "Authorization": f"Bearer {token}"}


def _store_ideas(settings: Settings) -> dict[str, str]:
    store = IdeaStore(settings.data_dir / "ideas.json")
    _ = store.add(parse_ideas(json.dumps(_BATCH)), datetime.now(UTC), "Etc/UTC")
    return {idea.spec.title: idea.id for idea in store.list_open()}


def _hold_files(monkeypatch: pytest.MonkeyPatch) -> tuple[threading.Event, threading.Event]:
    """Hold the erase between its commit and its file removal."""
    inside, release = threading.Event(), threading.Event()
    original = erase_module._erase_and_reseed  # pyright: ignore[reportPrivateUsage]

    def held(data_dir: Path, files: object) -> tuple[int, tuple[str, ...]]:
        inside.set()
        assert release.wait(HANG_GUARD_SECONDS)
        return original(data_dir, files)  # pyright: ignore[reportArgumentType]

    monkeypatch.setattr(erase_module, "_erase_and_reseed", held)
    return inside, release


def _accept(launcher: run_launch.RunLauncher, conversation_id: str, text: str) -> str:
    run_id = launcher.interactive(conversation_id, text, None, ())
    assert run_id is not None
    return run_id


def test_background_shell_jobs_die_before_the_erase_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by recheck-386-r3: background shell jobs were killed only after
    the data files were removed, so a running job could recreate files in
    workspace/. Kill every job before the erase starts."""
    shell = _FakeShell()
    app, _settings, local = _app(tmp_path, shell=shell)
    original = privacy_module.erase_max

    def recording(*args: Any, **kwargs: Any) -> Any:
        shell.events.append("erase")
        return original(*args, **kwargs)

    monkeypatch.setattr(privacy_module, "erase_max", recording)
    with cast(httpx.Client, TestClient(app, headers=local)) as client:
        erased = client.post("/v1/privacy/erase", json=_ERASE)
    assert erased.status_code == 200, erased.text
    assert "kill_all" in shell.events
    assert shell.events.index("kill_all") < shell.events.index("erase")


def test_every_idea_accept_is_refused_while_the_erase_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by recheck-386-r3: a schedule-type idea accept was not refused
    during an erase, and the erase then silently deleted the schedule it
    created. Refuse every idea accept while the erase gate is up."""
    app, settings, local = _app(tmp_path, provider=TurnProvider([[TextDelta("ok"), Done()]]))
    ideas = _store_ideas(settings)
    inside, release = _hold_files(monkeypatch)
    erased: list[httpx.Response] = []
    answers: list[tuple[str, httpx.Response]] = []
    with cast(httpx.Client, TestClient(app, headers=local)) as client:
        eraser = threading.Thread(
            target=lambda: erased.append(client.post("/v1/privacy/erase", json=_ERASE))
        )
        eraser.start()
        try:
            assert inside.wait(HANG_GUARD_SECONDS)
            for title in ("zqCHATzq", "zqSCHEDzq"):
                answers.append((title, client.post(f"/v1/ideas/{ideas[title]}/accept")))
        finally:
            release.set()
            eraser.join(HANG_GUARD_SECONDS)
        schedules = client.get("/v1/schedules").json()
        chats = client.get("/v1/conversations").json()
    assert erased and erased[0].status_code == 200, erased[0].text if erased else ""
    for kind, answer in answers:
        assert answer.status_code == 503, f"{kind}: {answer.text}"
        assert answer.json()["detail"]["code"] == ERASE_IN_PROGRESS
    assert schedules == []
    assert chats == []
    assert not (settings.data_dir / "ideas.json").exists()


def test_an_idea_accept_in_flight_does_not_put_the_erased_idea_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by recheck-386-r3: an idea accepted during an erase can put an
    erased idea back (a narrow race). An accept that took its idea before the
    gate went up must not restore it after the erase removed ideas.json."""
    app, settings, local = _app(tmp_path, provider=TurnProvider([[TextDelta("ok"), Done()]]))
    store = IdeaStore(settings.data_dir / "ideas.json")
    _ = store.add(parse_ideas(json.dumps(_BATCH)), datetime.now(UTC), "Etc/UTC")
    chat_id = next(idea.id for idea in store.list_open() if idea.spec.title == "zqCHATzq")
    took, release_take = threading.Event(), threading.Event()
    original_take = IdeaStore.take

    def held_take(self: IdeaStore, idea_id: str, retired: tuple[Any, ...]) -> Any:
        idea = original_take(self, idea_id, retired)
        if idea_id == chat_id:
            took.set()
            assert release_take.wait(HANG_GUARD_SECONDS)
        return idea

    monkeypatch.setattr(IdeaStore, "take", held_take)
    after_files, release_erase = threading.Event(), threading.Event()
    original_erase = privacy_module.erase_max

    def held_erase(*args: Any, **kwargs: Any) -> Any:
        result = original_erase(*args, **kwargs)
        after_files.set()
        assert release_erase.wait(HANG_GUARD_SECONDS)
        return result

    monkeypatch.setattr(privacy_module, "erase_max", held_erase)
    answered: list[httpx.Response] = []
    erased: list[httpx.Response] = []
    with cast(httpx.Client, TestClient(app, headers=local)) as client:
        accepter = threading.Thread(
            target=lambda: answered.append(client.post(f"/v1/ideas/{chat_id}/accept"))
        )
        accepter.start()
        eraser: threading.Thread | None = None
        try:
            assert took.wait(HANG_GUARD_SECONDS)
            eraser = threading.Thread(
                target=lambda: erased.append(client.post("/v1/privacy/erase", json=_ERASE))
            )
            eraser.start()
            assert after_files.wait(HANG_GUARD_SECONDS)
            release_take.set()
            accepter.join(HANG_GUARD_SECONDS)
            assert not accepter.is_alive()
        finally:
            release_take.set()
            release_erase.set()
            accepter.join(HANG_GUARD_SECONDS)
            if eraser is not None:
                eraser.join(HANG_GUARD_SECONDS)
        chats = client.get("/v1/conversations").json()
    assert answered and answered[0].status_code in (404, 503), answered[0].text
    assert erased and erased[0].status_code == 200, erased[0].text
    assert not (settings.data_dir / "ideas.json").exists()
    assert chats == []


def test_a_failed_stop_keeps_its_chats_held_when_the_erase_gate_lowers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by recheck-386-r3: if stopping all runs fails, lowering the erase
    gate also resumed the chats the stop meant to keep held."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        limits = replace(stop_limits(60, 60), advance_retry_seconds=(3600.0,))
        launcher = stop_launcher(settings, provider, limits, None)
        conversations = ConversationStore(settings.database_path)
        chat = conversations.create_conversation("chat")
        other = conversations.create_conversation("other")
        failing = _FailingEnds(monkeypatch)
        try:
            first = _accept(launcher, chat.id, "first")
            second = _accept(launcher, chat.id, "second")
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            failing.run_ids.update({first, second})
            with launcher.erase_gate.held():
                with pytest.raises(run_launch.StopAllIncomplete):
                    await launcher.stop_all()
                waiting = accept_chat_message(
                    settings.database_path, other.id, "later", settings.provider, None, ()
                )
                assert waiting is not None
            await asyncio.wait_for(provider.completed("later").wait(), HANG_GUARD_SECONDS)
            await asyncio.sleep(0)
            assert provider.prompts == ["first", "later"]
            assert launcher.advances.retrying() == frozenset()
            held = RunStore(settings.database_path).get_run(second)
            assert held is not None and held.status == "queued"
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_shutdown_during_the_erase_keeps_the_gate_up_until_it_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by recheck-386-r3: a shutdown during an erase lowered the erase
    gate while the erase still ran. The gate stays up until it finishes."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
        provider = TurnProvider([[TextDelta("ok"), Done()]])
        app = create_app(settings, provider)
        marker = (DEFAULT_TEMPLATES_DIR / "MEMORY.md").read_text(
            encoding="utf-8"
        ) + "\n- Lives in zqMARKzq.\n"
        _ = (settings.data_dir / "MEMORY.md").write_text(marker, encoding="utf-8")
        file = ensure_local_token(DeviceTokenStore(settings.database_path), settings.data_dir)
        headers = {"X-Max-API": "3", "Authorization": f"Bearer {file.read_text().strip()}"}
        inside, release = _hold_files(monkeypatch)
        gate = cast(BrowserService, app.state.browser).erase_gate
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://max.test", headers=headers
        ) as client:
            request = asyncio.create_task(client.post("/v1/privacy/erase", json=_ERASE))
            await asyncio.to_thread(inside.wait, HANG_GUARD_SECONDS)
            request.cancel()
            try:
                await asyncio.sleep(0.05)
                assert gate.up, "the gate lowered while the erase still ran"
            finally:
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await request
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while gate.up:
                    await asyncio.sleep(0.01)
        text = (settings.data_dir / "MEMORY.md").read_text(encoding="utf-8")
        assert "zqMARKzq" not in text

    asyncio.run(scenario())
