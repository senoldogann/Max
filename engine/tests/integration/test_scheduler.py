"""Scheduled runs fire, finish and record their outcome in their home chat."""

import asyncio
import json
import shlex
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from maxd.agent.firing_frames import SCHEDULED_FIRING_FRAME
from maxd.api import app as app_factory
from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.go_run import GO_CHAT_PROMPT
from maxd.desktop.service import DesktopError
from maxd.providers.base import ChatMessage
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.secrets import Secrets
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore, connect
from maxd.store.goals import ScheduleStore
from support.scheduler_fixture import (
    FakeClock,
    RecordingProvider,
    parse_time,
    run_ids,
    seed_schedule,
    wait_done,
)
from support.waits import HANG_GUARD_SECONDS


def test_cron_fires_once_per_slot_even_across_app_restart(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T08:59:50Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        schedule_id = seed_schedule(
            settings,
            ScheduleSpec(
                prompt="Summarize", kind="cron", cron="0 9 * * *", approval_mode="full_auto"
            ),
        )
        async with app.router.lifespan_context(app):
            assert await clock.slept() == 10.0
            assert run_ids(settings) == []
            await clock.advance("2026-12-10T09:00:00Z")
            assert await clock.slept() == 60.0
            await clock.advance("2026-12-10T09:00:01Z")
            assert await clock.slept() == 60.0
            [first_run] = run_ids(settings)
            # Leaving the lifespan interrupts a run still in flight.
            await wait_done(settings, first_run)

        restarted = create_app(settings, provider)
        async with restarted.router.lifespan_context(restarted):
            assert await clock.slept() == 60.0
            assert len(run_ids(settings)) == 1
            await clock.advance("2026-12-13T10:00:00Z")
            assert await clock.slept() == 60.0
            ids = run_ids(settings)
            assert len(ids) == 2
            for run_id in ids:
                await wait_done(settings, run_id)
            # Both slots append to the one home chat, and the second
            # run sees the first turn (task 566).
            assert provider.messages == [
                [ChatMessage(role="user", text="Summarize")],
                [
                    ChatMessage(role="user", text="Summarize"),
                    ChatMessage(role="assistant", text="done"),
                    ChatMessage(role="user", text="Summarize"),
                ],
            ]
            # The provider prompt carried the firing frame (task 228)
            # on the newest turn only, never on an earlier one.
            for turns in provider.raw_messages:
                assert SCHEDULED_FIRING_FRAME in turns[-1].text
                assert all(SCHEDULED_FIRING_FRAME not in turn.text for turn in turns[:-1])
            store = RunStore(settings.database_path)
            runs = [store.get_run(run_id) for run_id in ids]
            assert all(
                run and run.schedule_id == schedule_id and run.status == "done" for run in runs
            )
            assert len({run.conversation_id for run in runs if run}) == 1
        schedule = ScheduleStore(settings.database_path).get(schedule_id)
        assert schedule is not None and schedule.last_slot == parse_time("2026-12-13T09:00:00Z")
        # The firing frame reached the provider only, never the transcript.
        with closing(connect(settings.database_path)) as db:
            stored = [
                row[0]
                for row in db.execute(
                    "SELECT text FROM messages WHERE role = 'user' ORDER BY rowid"
                )
            ]
        assert stored == ["Summarize", "Summarize"]

    asyncio.run(scenario())


def test_scheduler_hold_blocks_firing_until_released_and_survives_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T08:59:50Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        token = DeviceTokenStore(settings.database_path).create_device_token("test")
        headers = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}
        seed_schedule(
            settings,
            ScheduleSpec(prompt="Summarize", kind="cron", cron="0 9 * * *"),
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers
            ) as client,
        ):
            assert await clock.slept() == 10.0
            held = await client.put("/v1/schedules/hold", json={"paused": True})
            assert held.status_code == 200 and held.json()["paused"] is True
            await clock.advance("2026-12-10T09:00:00Z")
            assert await clock.slept() == 60.0
            assert run_ids(settings) == []
            await clock.advance("2026-12-10T09:05:00Z")
            assert await clock.slept() == 60.0
            assert run_ids(settings) == []

        # The hold is stored, so a restart does not resume the schedules.
        restarted = create_app(settings, provider)
        async with (
            restarted.router.lifespan_context(restarted),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=restarted),
                base_url="http://test",
                headers=headers,
            ) as client,
        ):
            assert await clock.slept() == 60.0
            await clock.advance("2026-12-10T09:06:00Z")
            assert await clock.slept() == 60.0
            assert run_ids(settings) == []

            released = await client.put("/v1/schedules/hold", json={"paused": False})
            assert released.status_code == 200 and released.json()["paused"] is False
            assert await clock.slept() == 60.0
            [run_id] = run_ids(settings)
            await wait_done(settings, run_id)
            assert provider.messages == [[ChatMessage(role="user", text="Summarize")]]
            # Releasing fires the latest missed slot once, not every slot.
            await clock.advance("2026-12-10T09:07:00Z")
            assert await clock.slept() == 60.0
            assert run_ids(settings) == [run_id]

    asyncio.run(scenario())


def test_a_finished_schedule_opens_its_own_chat_and_feed_shows_the_final_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = Path(__file__).parents[1] / "unit/providers/fixtures/claude_reply_turns.jsonl"
    executable = tmp_path / "fake-claude"
    executable.write_text(f"#!/bin/sh\ncat >/dev/null\ncat {shlex.quote(str(fixture))}\n")
    executable.chmod(0o700)

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, ClaudeSubscriptionProvider(executable, tmp_path))
        token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
        seed_schedule(
            settings,
            ScheduleSpec(
                prompt="Review weekly notes",
                kind="once",
                run_at=clock.now(),
                approval_mode="ask_risky",
            ),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
        ) as client:
            chat = await client.post("/v1/conversations", json={"title": "My chat"})
            assert chat.status_code == 201
            original_chat_id = chat.json()["id"]
            async with app.router.lifespan_context(app):
                await clock.slept()
                [run_id] = run_ids(settings)
                async with asyncio.timeout(HANG_GUARD_SECONDS):
                    stream = await client.get(f"/v1/runs/{run_id}/events")
                assert stream.status_code == 200
                events = [
                    json.loads(line.removeprefix("data: "))
                    for line in stream.text.splitlines()
                    if line.startswith("data: ")
                ]
                assert [event for event in events if event["type"] == "text_delta"] == [
                    {"type": "text_delta", "text": "I will "},
                    {"type": "text_delta", "text": "check the notes."},
                    {
                        "type": "text_delta",
                        "text": "\n\nThe weekly notes ",
                        "starts_turn": True,
                    },
                    {"type": "text_delta", "text": "are ready."},
                ]
                assert events[-1]["type"] == "done"
                feed = await client.get("/v1/feed?limit=1")
                assert feed.status_code == 200
                [item] = feed.json()
                assert item["id"] == run_id
                assert item["summary"] == "The weekly notes are ready."
                scheduled_chat_id = item["conversation_id"]
                assert scheduled_chat_id != original_chat_id
                original = await client.get(f"/v1/conversations/{original_chat_id}/messages")
                assert original.status_code == 200 and original.json() == []
                scheduled = await client.get(f"/v1/conversations/{scheduled_chat_id}/messages")
                assert scheduled.status_code == 200
                assert [(message["role"], message["text"]) for message in scheduled.json()] == [
                    ("user", "Review weekly notes"),
                    ("assistant", "The weekly notes are ready."),
                ]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("provider_name", "mode", "needs_desktop", "message"),
    [
        ("claude-subscription", "full_auto", True, "Unlock the Mac"),
    ],
)
def test_blocked_schedule_records_error_without_calling_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider_name: str,
    mode: str,
    needs_desktop: bool,
    message: str,
) -> None:
    def locked() -> None:
        raise DesktopError("Unlock the Mac before using desktop controls.")

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        monkeypatch.setattr(app_factory, "require_desktop_ready", locked)
        app = create_app(settings, provider)
        schedule_id = seed_schedule(
            settings,
            ScheduleSpec.model_validate(
                {
                    "prompt": "Tell me",
                    "kind": "once",
                    "run_at": clock.now(),
                    "provider": provider_name,
                    "approval_mode": mode,
                    "needs_desktop": needs_desktop,
                }
            ),
        )
        async with app.router.lifespan_context(app):
            await clock.slept()
            # The blocked run writes its terminal event on a worker thread.
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not run_ids(settings):
                    await asyncio.sleep(0.01)
            [run_id] = run_ids(settings)
            await wait_done(settings, run_id)
            assert not provider.messages
            store = RunStore(settings.database_path)
            run = store.get_run(run_id)
            assert run is not None and run.status == "error"
            assert run.provider == provider_name and run.approval_mode == mode
            assert run.schedule_id == schedule_id
            [event] = store.list_events(run_id, 0)
            assert event.type == "error" and message in str(event.data["message"])

    asyncio.run(scenario())


def test_blocked_schedule_runs_once_after_the_provider_is_fixed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        blocked_app = create_app(settings, provider)
        schedule_id = seed_schedule(
            settings,
            ScheduleSpec(
                prompt="Tell me",
                kind="once",
                run_at=clock.now(),
                provider="opencode-go",
                approval_mode="ask_risky",
            ),
        )
        async with blocked_app.router.lifespan_context(blocked_app):
            assert await clock.slept() == 60.0
            assert run_ids(settings) == []

        await clock.advance("2026-12-10T09:05:00Z")
        fixed = Settings(data_dir=tmp_path, provider="opencode-go")
        # Task 374: a Go run fails closed unless the provider really is
        # OpenCode Go on a standalone public prompt, so the fixed app gets
        # the real provider over a mock wire, not the recording double the
        # red PR #381 suite still injected here.
        bodies: list[dict[str, object]] = []

        def intercept(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content))
            choice = json.dumps(
                {"choices": [{"delta": {"content": "Done."}, "finish_reason": "stop"}]}
            )
            return httpx.Response(200, text=f"data: {choice}\n\ndata: [DONE]\n\n")

        async with httpx.AsyncClient(transport=httpx.MockTransport(intercept)) as remote:
            go = OpenCodeGo(remote, Secrets({"MAX_OPENCODE_GO_KEY": "fake-key"}, None), "fake", ())
            fixed_app = create_app(fixed, go)
            async with fixed_app.router.lifespan_context(fixed_app):
                assert await clock.slept() == 60.0
                [run_id] = run_ids(settings)
                await wait_done(settings, run_id)
                run = RunStore(settings.database_path).get_run(run_id)
                assert run is not None and run.status == "done"
                assert run.schedule_id == schedule_id and run.provider == "opencode-go"
                # Only the schedule prompt leaves, tool-free, under the
                # standalone Go system prompt: no history, memory or tools.
                assert len(bodies) == 1
                assert bodies[0]["messages"] == [
                    {"role": "system", "content": GO_CHAT_PROMPT},
                    {"role": "user", "content": "Tell me"},
                ]
                assert "tools" not in bodies[0]
                await clock.advance("2026-12-10T09:06:00Z")
                assert await clock.slept() == 60.0
                assert run_ids(settings) == [run_id]
        schedule = ScheduleStore(settings.database_path).get(schedule_id)
        assert schedule is not None and schedule.last_slot == parse_time("2026-12-10T09:00:00Z")

    asyncio.run(scenario())


def test_follow_up_in_a_scheduled_chat_keeps_the_schedule_approval_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        token = DeviceTokenStore(settings.database_path).create_device_token("test")
        seed_schedule(
            settings,
            ScheduleSpec(
                prompt="Tell me",
                kind="once",
                run_at=clock.now(),
                approval_mode="ask_risky",
            ),
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
            ) as client,
        ):
            assert await clock.slept() == 60.0
            [run_id] = run_ids(settings)
            store = RunStore(settings.database_path)
            run = store.get_run(run_id)
            assert run is not None and run.approval_mode == "ask_risky"
            chats = await client.get("/v1/conversations")
            assert chats.status_code == 200
            [chat] = [row for row in chats.json() if row["id"] == run.conversation_id]
            assert chat["approval_mode"] == "ask_risky"
            follow_up = await client.post(
                f"/v1/conversations/{run.conversation_id}/messages",
                json={"text": "And then?"},
            )
            assert follow_up.status_code == 201, follow_up.text
            follow_run = store.get_run(follow_up.json()["run_id"])
            assert follow_run is not None and follow_run.approval_mode == "ask_risky"

    asyncio.run(scenario())
