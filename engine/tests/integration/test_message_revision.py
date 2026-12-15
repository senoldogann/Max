"""Editing a sent message and asking for another answer.

Both routes cut the chat at one turn and answer it again, so the tests check
the provider's history (what the cut leaves the next run to see), the stored
messages, and the two refusals: a chat with a reply in flight and a message
that is not a turn the route can cut.
"""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore, db, migrations
from maxd.store.chat_steering import claim_steered_messages
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS


class NumberedReply:
    """Answers every turn with "reply to <text>", counting the calls."""

    def __init__(self) -> None:
        self.histories: list[list[str]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.histories.append([owner_text(item) for item in messages])
        yield TextDelta(f"reply {len(self.histories)} to {owner_text(messages[-1])}")
        yield Done()


class HeldFirstReply(NumberedReply):
    """Holds the first run until the test releases it."""

    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.histories.append([owner_text(item) for item in messages])
        if len(self.histories) == 1:
            self.started.set()
            await self.release.wait()
        yield TextDelta(f"reply {len(self.histories)} to {owner_text(messages[-1])}")
        yield Done()


def _headers(settings: Settings) -> dict[str, str]:
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    return {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}


async def _open_chat(
    client: httpx.AsyncClient, headers: dict[str, str], provider: NumberedReply
) -> tuple[str, list[dict[str, str]]]:
    """One finished exchange: "first" and its reply, run to completion."""
    created = await client.post("/v1/conversations", headers=headers, json={})
    assert created.status_code == 201
    path = f"/v1/conversations/{created.json()['id']}/messages"
    first = await client.post(path, headers=headers, json={"text": "first"})
    assert first.status_code == 201
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        await client.get(f"/v1/runs/{first.json()['run_id']}/events", headers=headers)
    stored = (await client.get(path, headers=headers)).json()
    assert [item["text"] for item in stored] == ["first", "reply 1 to first"]
    return created.json()["id"], stored


def test_editing_a_message_cuts_its_reply_and_answers_the_new_text(tmp_path: Path) -> None:
    asyncio.run(_editing_a_message_cuts_its_reply_and_answers_the_new_text(tmp_path))


async def _editing_a_message_cuts_its_reply_and_answers_the_new_text(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = NumberedReply()
    app = create_app(settings, provider)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        conversation_id, stored = await _open_chat(client, headers, provider)
        path = f"/v1/conversations/{conversation_id}/messages"
        edited = await client.post(
            f"{path}/{stored[0]['id']}/edit", headers=headers, json={"text": "second"}
        )
        assert edited.status_code == 201
        assert edited.json()["run_state"] == "running"
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{edited.json()['run_id']}/events", headers=headers)

        # The cut turn is all the provider saw, and the old reply is gone.
        assert provider.histories[-1] == ["second"]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["second", "reply 2 to second"]
        assert history[0]["run_id"] == edited.json()["run_id"]

        # The cut run keeps its record in Activity: the reply left the chat,
        # the run that produced it stays.
        runs = RunStore(settings.database_path).list_runs(conversation_id)
        assert [run.status for run in runs] == ["done", "done"]


def test_asking_again_on_the_reply_answers_the_same_turn_once_more(tmp_path: Path) -> None:
    asyncio.run(_asking_again_on_the_reply_answers_the_same_turn_once_more(tmp_path))


async def _asking_again_on_the_reply_answers_the_same_turn_once_more(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = NumberedReply()
    app = create_app(settings, provider)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        conversation_id, stored = await _open_chat(client, headers, provider)
        path = f"/v1/conversations/{conversation_id}/messages"
        again = await client.post(f"{path}/{stored[1]['id']}/regenerate", headers=headers)
        assert again.status_code == 201
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{again.json()['run_id']}/events", headers=headers)

        assert provider.histories[-1] == ["first"]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["first", "reply 2 to first"]
        # The owner's message is the one the new run answers.
        assert history[0]["run_id"] == again.json()["run_id"]
        assert history[0]["created_at"] == stored[0]["created_at"]


def test_asking_again_on_a_failed_turn_keeps_the_owner_message(tmp_path: Path) -> None:
    asyncio.run(_asking_again_on_a_failed_turn_keeps_the_owner_message(tmp_path))


async def _asking_again_on_a_failed_turn_keeps_the_owner_message(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    held = HeldFirstReply()
    app = create_app(settings, held)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=headers, json={"text": "first"})
        await asyncio.wait_for(held.started.wait(), HANG_GUARD_SECONDS)
        owner = (await client.get(path, headers=headers)).json()[0]["id"]
        busy = await client.post(f"{path}/{owner}/regenerate", headers=headers)
        assert busy.status_code == 409
        assert "Stop it first" in busy.json()["detail"]

        held.release.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{first.json()['run_id']}/events", headers=headers)
        stored = (await client.get(path, headers=headers)).json()
        again = await client.post(f"{path}/{stored[0]['id']}/regenerate", headers=headers)
        assert again.status_code == 201
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{again.json()['run_id']}/events", headers=headers)
        assert held.histories[-1] == ["first"]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["first", "reply 2 to first"]


def test_a_reply_cannot_be_edited_and_an_unknown_message_is_404(tmp_path: Path) -> None:
    asyncio.run(_a_reply_cannot_be_edited_and_an_unknown_message_is_404(tmp_path))


async def _a_reply_cannot_be_edited_and_an_unknown_message_is_404(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = NumberedReply()
    app = create_app(settings, provider)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        conversation_id, stored = await _open_chat(client, headers, provider)
        path = f"/v1/conversations/{conversation_id}/messages"
        reply_edit = await client.post(
            f"{path}/{stored[1]['id']}/edit", headers=headers, json={"text": "changed"}
        )
        assert reply_edit.status_code == 422
        assert "your own message" in reply_edit.json()["detail"]
        missing = str(uuid4())
        for route in ("edit", "regenerate"):
            unknown = await client.post(
                f"{path}/{missing}/{route}",
                headers=headers,
                json={"text": "changed"} if route == "edit" else {},
            )
            assert unknown.status_code == 404
        other = await client.post("/v1/conversations", headers=headers, json={})
        elsewhere = await client.post(
            f"/v1/conversations/{other.json()['id']}/messages/{stored[0]['id']}/regenerate",
            headers=headers,
        )
        assert elsewhere.status_code == 404
        # Nothing was cut: the exchange is still whole.
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["first", "reply 1 to first"]


async def _chat_with_queued_reminder(
    client: httpx.AsyncClient, headers: dict[str, str], settings: Settings, held: HeldFirstReply
) -> tuple[str, list[dict[str, str]]]:
    """An owner exchange with a one-off reminder queued while it ran.

    The reminder row is inserted before the owner's reply (it queued
    behind the running question), but the transcript places it after
    that reply. Both runs finish before the caller revises anything.
    """
    created = await client.post("/v1/conversations", headers=headers, json={})
    conversation_id = created.json()["id"]
    path = f"/v1/conversations/{conversation_id}/messages"
    first = await client.post(path, headers=headers, json={"text": "first"})
    assert first.status_code == 201
    await asyncio.wait_for(held.started.wait(), HANG_GUARD_SECONDS)
    at = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    schedules = ScheduleStore(settings.database_path)
    schedule = schedules.create_from_chat(
        ScheduleSpec(prompt="Remind me", kind="once", run_at=at),
        datetime(2026, 12, 14, 8, 0, tzinfo=UTC),
        conversation_id,
    )
    queued = enqueue(
        settings.database_path,
        MessageRun(
            None, schedule.prompt, schedule.provider, schedule.approval_mode, DueSlot(schedule, at)
        ),
    )
    assert queued is not None and queued.conversation_id == conversation_id
    held.release.set()
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        await client.get(f"/v1/runs/{first.json()['run_id']}/events", headers=headers)
    # The owner's finish advances the chat, so the queued reminder
    # claims and answers through the provider like any queued turn.
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        await client.get(f"/v1/runs/{queued.id}/events", headers=headers)
    stored = (await client.get(path, headers=headers)).json()
    assert [item["text"] for item in stored] == [
        "first",
        "reply 1 to first",
        "Remind me",
        "reply 2 to Remind me",
    ]
    return conversation_id, stored


def test_regenerating_a_reply_queued_behind_a_reminder_answers_the_owner(
    tmp_path: Path,
) -> None:
    """PR #428 review N1: the reminder row sits between the owner's
    question and its reply in insert order, so resolving the reply by
    the nearest preceding user row relaunched the reminder instead."""
    asyncio.run(_regenerating_a_reply_queued_behind_a_reminder_answers_the_owner(tmp_path))


async def _regenerating_a_reply_queued_behind_a_reminder_answers_the_owner(
    tmp_path: Path,
) -> None:
    settings = Settings(data_dir=tmp_path)
    held = HeldFirstReply()
    app = create_app(settings, held)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        conversation_id, stored = await _chat_with_queued_reminder(client, headers, settings, held)
        path = f"/v1/conversations/{conversation_id}/messages"
        again = await client.post(f"{path}/{stored[1]['id']}/regenerate", headers=headers)
        assert again.status_code == 201
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{again.json()['run_id']}/events", headers=headers)

        # The owner's turn is asked again; the reminder turn, later in
        # the transcript, is cut with the old reply.
        assert held.histories[-1] == ["first"]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["first", "reply 3 to first"]
        assert history[0]["run_id"] == again.json()["run_id"]


def test_a_scheduled_turn_and_its_reply_cannot_be_revised(tmp_path: Path) -> None:
    """PR #428 review N1: editing or regenerating a scheduled turn (or
    regenerating its reply) would relaunch it as an owner run."""
    asyncio.run(_a_scheduled_turn_and_its_reply_cannot_be_revised(tmp_path))


async def _a_scheduled_turn_and_its_reply_cannot_be_revised(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    held = HeldFirstReply()
    app = create_app(settings, held)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        conversation_id, stored = await _chat_with_queued_reminder(client, headers, settings, held)
        path = f"/v1/conversations/{conversation_id}/messages"
        for message, route in (
            (stored[2], "edit"),
            (stored[2], "regenerate"),
            (stored[3], "regenerate"),
        ):
            refused = await client.post(
                f"{path}/{message['id']}/{route}",
                headers=headers,
                json={"text": "changed"} if route == "edit" else {},
            )
            assert refused.status_code == 422, (route, refused.text)
        # Nothing was cut and no run started.
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == [item["text"] for item in stored]
        assert len(held.histories) == 2


def _legacy_scheduled_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Settings, str, str, str]:
    """A version 22 scheduled chat, upgraded and its schedule deleted.

    The prompt and reply carry no run_id and no kind; the prompt shares
    the scheduled run's exact created_at, the only link the Feed's
    legacy title match (and the revision guard) can still see.
    Returns the settings, conversation id, prompt id and reply id.
    """
    settings = Settings(data_dir=tmp_path)
    path = settings.database_path
    conversation_id, prompt_id, reply_id = uuid4().hex, uuid4().hex, uuid4().hex
    stamp = "2026-12-12T09:00:00+00:00"
    finished = "2026-12-12T09:01:00+00:00"
    shipped = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped[:22])
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES (?, ?, ?)",
            (conversation_id, "Original title", stamp),
        )
        connection.execute(
            "INSERT INTO schedules (id, prompt, kind, cron, timezone, needs_desktop,"
            " approval_mode, provider, enabled, created_at) VALUES"
            " ('s-legacy', 'Original title', 'cron', '0 9 * * *', 'Europe/Helsinki', 0,"
            " 'ask_risky', 'claude-subscription', 1, ?)",
            (stamp,),
        )
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, finished_at,"
            " schedule_id) VALUES ('r-legacy', ?, 'done', ?, ?, 's-legacy')",
            (conversation_id, stamp, finished),
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES (?, ?, 'user', 'Original title', ?)",
            (prompt_id, conversation_id, stamp),
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES (?, ?, 'assistant', 'Scheduled answer', ?)",
            (reply_id, conversation_id, finished),
        )
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute("DELETE FROM schedules WHERE id = 's-legacy'")
    return settings, conversation_id, prompt_id, reply_id


def test_a_legacy_scheduled_prompt_cannot_be_revised_after_the_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #428 re-check N1: a version 22 prompt has no kind and no
    run_id, so the scheduled-turn guard missed it; editing or asking
    it again relaunched it as an owner run and deleted the reply."""
    asyncio.run(_a_legacy_scheduled_prompt_cannot_be_revised(tmp_path, monkeypatch))


async def _a_legacy_scheduled_prompt_cannot_be_revised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, conversation_id, prompt_id, reply_id = _legacy_scheduled_chat(tmp_path, monkeypatch)
    provider = NumberedReply()
    app = create_app(settings, provider)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        path = f"/v1/conversations/{conversation_id}/messages"
        for message_id, route in (
            (prompt_id, "edit"),
            (prompt_id, "regenerate"),
            (reply_id, "regenerate"),
        ):
            refused = await client.post(
                f"{path}/{message_id}/{route}",
                headers=headers,
                json={"text": "Edited"} if route == "edit" else {},
            )
            assert refused.status_code == 422, (route, refused.text)
        # The history is unchanged and the provider was never called.
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["Original title", "Scheduled answer"]
        assert provider.histories == []


def test_an_owner_follow_up_in_a_legacy_scheduled_chat_stays_revisable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #428 re-check N1 guard rail: the legacy match is narrow, so a
    genuine owner follow-up in the same 'schedule' conversation (its
    message linked to its own owner run) can still be asked again."""
    asyncio.run(_an_owner_follow_up_in_a_legacy_scheduled_chat(tmp_path, monkeypatch))


async def _an_owner_follow_up_in_a_legacy_scheduled_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, conversation_id, _prompt_id, _reply_id = _legacy_scheduled_chat(tmp_path, monkeypatch)
    provider = NumberedReply()
    app = create_app(settings, provider)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        path = f"/v1/conversations/{conversation_id}/messages"
        sent = await client.post(path, headers=headers, json={"text": "follow-up"})
        assert sent.status_code == 201, sent.text
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{sent.json()['run_id']}/events", headers=headers)
        stored = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in stored] == [
            "Original title",
            "Scheduled answer",
            "follow-up",
            "reply 1 to follow-up",
        ]
        again = await client.post(f"{path}/{stored[3]['id']}/regenerate", headers=headers)
        assert again.status_code == 201, again.text
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{again.json()['run_id']}/events", headers=headers)
        assert provider.histories[-1] == ["Original title", "Scheduled answer", "follow-up"]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == [
            "Original title",
            "Scheduled answer",
            "follow-up",
            "reply 2 to follow-up",
        ]


class HeldSecondReply(NumberedReply):
    """Holds the second run (the regenerated one) until released."""

    def __init__(self) -> None:
        super().__init__()
        self.second_started = asyncio.Event()
        self.release = asyncio.Event()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.histories.append([owner_text(item) for item in messages])
        if len(self.histories) == 2:
            self.second_started.set()
            await self.release.wait()
        yield TextDelta(f"reply {len(self.histories)} to {owner_text(messages[-1])}")
        yield Done()


def test_regenerating_a_reply_carries_the_messages_that_steered_into_it(
    tmp_path: Path,
) -> None:
    """PR #428 re-check N4: the correction steered into the old run, so
    asking its reply again must carry the correction to the new run;
    patch 783 left it pointing at the old run, the provider never saw
    it and the new answer landed before it."""
    asyncio.run(_regenerating_a_reply_carries_steered_messages(tmp_path))


async def _regenerating_a_reply_carries_steered_messages(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    held = HeldFirstReply()
    app = create_app(settings, held)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        conversation_id = created.json()["id"]
        path = f"/v1/conversations/{conversation_id}/messages"
        first = await client.post(path, headers=headers, json={"text": "first"})
        assert first.status_code == 201
        await asyncio.wait_for(held.started.wait(), HANG_GUARD_SECONDS)
        for text in ("Use the corrected figures", "And quote them in euros"):
            correction = await client.post(path, headers=headers, json={"text": text})
            assert correction.status_code == 201
        claimed = claim_steered_messages(settings.database_path, first.json()["run_id"])
        assert [item.text for item in claimed] == [
            "Use the corrected figures",
            "And quote them in euros",
        ]
        held.release.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{first.json()['run_id']}/events", headers=headers)
        stored = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in stored] == [
            "first",
            "Use the corrected figures",
            "And quote them in euros",
            "reply 1 to first",
        ]

        again = await client.post(f"{path}/{stored[3]['id']}/regenerate", headers=headers)
        assert again.status_code == 201, again.text
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{again.json()['run_id']}/events", headers=headers)

        # The provider is asked the question and the correction, in
        # order, and the new answer follows both in the transcript.
        assert held.histories[-1] == [
            "first",
            "Use the corrected figures",
            "And quote them in euros",
        ]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == [
            "first",
            "Use the corrected figures",
            "And quote them in euros",
            "reply 2 to And quote them in euros",
        ]
        assert history[1]["steered_into"] == again.json()["run_id"]
        assert history[2]["steered_into"] == again.json()["run_id"]


def test_a_regenerated_run_leaves_an_unrelated_queued_turn_out(tmp_path: Path) -> None:
    """PR #428 re-check N4 guard rail: carrying steered messages into
    the regenerated run must not pull a later queued turn into its
    provider input; that turn still runs next, on its own."""
    asyncio.run(_a_regenerated_run_leaves_an_unrelated_queued_turn_out(tmp_path))


async def _a_regenerated_run_leaves_an_unrelated_queued_turn_out(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = HeldSecondReply()
    app = create_app(settings, provider)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        conversation_id, stored = await _open_chat(client, headers, provider)
        path = f"/v1/conversations/{conversation_id}/messages"
        again = await client.post(f"{path}/{stored[1]['id']}/regenerate", headers=headers)
        assert again.status_code == 201, again.text
        await asyncio.wait_for(provider.second_started.wait(), HANG_GUARD_SECONDS)
        queued = await client.post(path, headers=headers, json={"text": "unrelated"})
        assert queued.status_code == 201
        provider.release.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{again.json()['run_id']}/events", headers=headers)
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{queued.json()['run_id']}/events", headers=headers)

        # The regenerated run saw only its own turn; the queued turn
        # ran after it and saw the regenerated answer.
        assert provider.histories[1] == ["first"]
        assert provider.histories[2] == ["first", "reply 2 to first", "unrelated"]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == [
            "first",
            "reply 2 to first",
            "unrelated",
            "reply 3 to unrelated",
        ]
