"""Task 938, found reviewing #1074: draft Send and privacy erase share an order."""

import asyncio
import threading
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import AbstractContextManager, asynccontextmanager
from pathlib import Path

import httpx
import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.api import create_app, message_drafts, privacy
from maxd.api.not_started import ERASE_IN_PROGRESS
from maxd.api.parts import EngineParts
from maxd.messages.logic import Recipient
from maxd.privacy.erase import EraseResult
from maxd.providers.base import Done
from maxd.rich_items import encode_items, message_draft_item
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message, finish_chat_message
from maxd.store.local_token import ensure_local_token
from maxd.store.message_drafts import MessageDraftStore, draft_revision
from support.waits import HANG_GUARD_SECONDS

_TO = "+15550100000"
_TEXT = "Synthetic draft text"


class _Sender:
    def __init__(self) -> None:
        self.entered, self.release = asyncio.Event(), asyncio.Event()
        self.calls: list[tuple[Recipient, str]] = []
        self.failure: Exception | None = None

    async def send(self, recipient: Recipient, text: str) -> None:
        self.calls.append((recipient, text))
        self.entered.set()
        await self.release.wait()
        if self.failure is not None:
            raise self.failure


class _Case:
    def __init__(self, path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.settings = settings = Settings(data_dir=path / "data", log_dir=path / "logs")
        self.sender = _Sender()
        monkeypatch.setattr(message_drafts, "AppleScriptSender", lambda: self.sender)
        self.app = create_app(settings, None)
        token = ensure_local_token(DeviceTokenStore(settings.database_path), settings.data_dir)
        self.headers = {"X-Max-API": "3", "Authorization": f"Bearer {token.read_text().strip()}"}
        chat = ConversationStore(settings.database_path).create_conversation("fixture")
        assert accept_chat_message(settings.database_path, chat.id, "draft it", "fake", "owner")
        run = claim_next_chat_message(settings.database_path, chat.id)
        assert run
        self.store = MessageDraftStore(settings.database_path)
        self.draft = self.store.create(chat.id, run.id, _TO, _TEXT)
        items = encode_items([message_draft_item(self.draft.id, _TO, _TEXT)])
        assert finish_chat_message(settings.database_path, run, Done(), "drafted", items, 1)
        self.quiet, self.release_quiet = asyncio.Event(), asyncio.Event()
        self.release_quiet.set()
        self.status_at_erase: list[str] = []
        quiet, erase = privacy._quiet, privacy.erase_max  # pyright: ignore[reportPrivateUsage]

        async def watch_quiet(settings: Settings, parts: EngineParts) -> tuple[str, ...]:
            unclosed = await quiet(settings, parts)
            self.quiet.set()
            await self.release_quiet.wait()
            return unclosed

        def watch_erase(
            settings: Settings,
            held: Sequence[AbstractContextManager[object]],
            on_committed: Callable[[tuple[int, ...]], None],
        ) -> EraseResult:
            self.status_at_erase.append(self.status())
            return erase(settings, held, on_committed)

        monkeypatch.setattr(privacy, "_quiet", watch_quiet)
        monkeypatch.setattr(privacy, "erase_max", watch_erase)

    def status(self) -> str:
        current = self.store.get(self.draft.id)
        return current.status if current else "absent"

    @asynccontextmanager
    async def client(self) -> AsyncGenerator[httpx.AsyncClient]:
        async with (
            asyncio.timeout(HANG_GUARD_SECONDS),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://max.test",
                headers=self.headers,
            ) as client,
        ):
            yield client

    async def send(self, client: httpx.AsyncClient) -> httpx.Response:
        return await client.post(
            f"/v1/message-drafts/{self.draft.id}/send",
            json={"revision": draft_revision(self.draft)},
        )

    @staticmethod
    async def erase(client: httpx.AsyncClient) -> httpx.Response:
        return await client.post("/v1/privacy/erase", json={"confirm": "erase"})

    def assert_erased(self, answer: httpx.Response) -> None:
        assert answer.status_code == 200 and answer.json()["failed_paths"] == []
        assert self.status() == "absent"
        assert not ConversationStore(self.settings.database_path).list_conversations(None)


def _assert_refused(answer: httpx.Response) -> None:
    assert answer.status_code == 409, answer.text
    assert answer.json()["detail"]["code"] == ERASE_IN_PROGRESS


def test_erase_first_refuses_send_without_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        case = _Case(tmp_path, monkeypatch)
        case.release_quiet.clear()
        case.sender.release.set()
        async with case.client() as client, asyncio.TaskGroup() as group:
            erasing = group.create_task(case.erase(client))
            try:
                await case.quiet.wait()
                _assert_refused(await case.send(client))
                assert case.status() == "pending" and case.sender.calls == []
            finally:
                case.release_quiet.set()
            case.assert_erased(await erasing)
        assert case.sender.calls == [] and case.status_at_erase == ["pending"]

    asyncio.run(scenario())


@pytest.mark.parametrize("cancel", [False, True])
def test_erase_drains_started_delivery_and_its_settle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, cancel: bool
) -> None:
    async def scenario() -> None:
        case = _Case(tmp_path, monkeypatch)
        async with case.client() as client, asyncio.TaskGroup() as group:
            sending = group.create_task(case.send(client))
            try:
                await case.sender.entered.wait()
                erasing = group.create_task(case.erase(client))
                await case.quiet.wait()
                assert case.status() == "sending"
                _assert_refused(await case.send(client))
                if cancel:
                    sending.cancel()
                    await asyncio.sleep(0)  # Deliver caller cancellation while dispatch is held.
                    assert not sending.done()
                assert not erasing.done()
            finally:
                case.sender.release.set()
            if cancel:
                with pytest.raises(asyncio.CancelledError):
                    await sending
            else:
                assert (await sending).status_code == 200
            case.assert_erased(await erasing)
            assert (await case.send(client)).status_code == 404
        assert case.sender.calls == [(Recipient("handle", _TO), _TEXT)]
        assert case.status_at_erase == ["sent"]
        assert not any(r.name == message_drafts.__name__ for r in caplog.records)

    asyncio.run(scenario())


def _hold_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Callable[[], Awaitable[None]], Callable[[], None]]:
    entered, release = threading.Event(), threading.Event()

    def hold[**P, T](admit: Callable[P, T]) -> Callable[P, T]:
        def paused(*args: P.args, **kwargs: P.kwargs) -> T:
            try:
                return admit(*args, **kwargs)
            finally:
                entered.set()
                assert release.wait(HANG_GUARD_SECONDS)

        return paused

    async def wait() -> None:
        assert await asyncio.to_thread(entered.wait, HANG_GUARD_SECONDS)

    monkeypatch.setattr(MessageDraftStore, "admit", hold(MessageDraftStore.admit))
    return wait, release.set


def _hold_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Callable[[], Awaitable[bool]], Callable[[], None]]:
    entered, release = asyncio.Event(), asyncio.Event()
    gate_class = message_drafts._CardApprovedGate  # pyright: ignore[reportPrivateUsage]
    check = gate_class.check

    async def held_policy(
        gate: message_drafts._CardApprovedGate,  # pyright: ignore[reportPrivateUsage]
        run: RunContext,
        tool: str,
        target: ToolTarget,
    ) -> GateDecision:
        decision = await check(gate, run, tool, target)
        entered.set()
        await release.wait()
        return decision

    monkeypatch.setattr(gate_class, "check", held_policy)
    return entered.wait, release.set


@pytest.mark.parametrize(
    ("hold", "cancel"), [("claim", False), ("policy", False), ("claim", True), ("policy", True)]
)
def test_erase_before_dispatch_restores_pending_before_erasing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hold: str, cancel: bool
) -> None:
    async def scenario() -> None:
        case = _Case(tmp_path, monkeypatch)
        pause = _hold_policy if hold == "policy" else _hold_claim
        wait, release = pause(monkeypatch)
        case.sender.release.set()
        async with case.client() as client, asyncio.TaskGroup() as group:
            sending = group.create_task(case.send(client))
            try:
                await wait()
                assert case.status() == "sending"
                erasing = group.create_task(case.erase(client))
                await case.quiet.wait()
                if cancel:
                    sending.cancel()
                    await asyncio.sleep(0)  # Let the caller enter cleanup before cancelling again.
                    assert not sending.done()
                    sending.cancel()
            finally:
                release()
            if cancel:
                with pytest.raises(asyncio.CancelledError):
                    await sending
            else:
                _assert_refused(await sending)
            case.assert_erased(await erasing)
        assert case.sender.calls == [] and case.status_at_erase == ["pending"]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("failure_type", "field", "value"),
    [(TimeoutError, "status_code", 409), (RuntimeError, "failure_type", "RuntimeError")],
)
def test_cancelled_send_does_not_return_its_later_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure_type: type[Exception],
    field: str,
    value: int | str,
) -> None:
    """Task 944, #1116 review: the request's cancellation used to lose to the child error."""

    async def scenario() -> None:
        case = _Case(tmp_path, monkeypatch)
        case.sender.failure = failure_type("synthetic private error text")
        async with case.client() as client:
            sending = asyncio.create_task(case.send(client))
            try:
                await case.sender.entered.wait()
                sending.cancel("original cancellation")
                await asyncio.sleep(0)  # Let the caller start draining before the second cancel.
                assert not sending.done()
                sending.cancel("later cancellation")
            finally:
                case.sender.release.set()
            with pytest.raises(asyncio.CancelledError, match="original cancellation") as cancelled:
                await sending
            assert cancelled.value.args == ("original cancellation",)
        assert case.sender.calls == [(Recipient("handle", _TO), _TEXT)]
        assert case.status() == "delivery_unknown"
        records = [r for r in caplog.records if r.name == message_drafts.__name__]
        assert [r.getMessage() for r in records] == ["draft_send_failed_after_cancellation"]
        assert getattr(records[0], field) == value
        assert records[0].exc_info is None
        for private in (_TO, _TEXT, case.draft.id, "synthetic private error text"):
            assert private not in repr(vars(records[0]))

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("missing", "status", "detail"),
    [(True, 404, "message draft not found"), (False, 409, {"code": "draft_changed"})],
)
def test_erase_does_not_mask_an_already_refused_claim(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    missing: bool,
    status: int,
    detail: str | dict[str, str],
) -> None:
    """Task 944, #1116 review: erase used to replace a real admission failure."""

    async def scenario() -> None:
        case = _Case(tmp_path, monkeypatch)
        wait, release = _hold_claim(monkeypatch)
        case.sender.release.set()
        draft_id = "missing" if missing else case.draft.id
        async with case.client() as client, asyncio.TaskGroup() as group:
            sending = group.create_task(
                client.post(f"/v1/message-drafts/{draft_id}/send", json={"revision": "0" * 64})
            )
            try:
                await wait()
                erasing = group.create_task(case.erase(client))
                await case.quiet.wait()
            finally:
                release()
            answer = await sending
            assert (answer.status_code, answer.json()["detail"]) == (status, detail)
            case.assert_erased(await erasing)
        assert case.sender.calls == [] and case.status_at_erase == ["pending"]

    asyncio.run(scenario())


def test_edit_and_discard_cannot_put_an_erased_draft_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 944, #1116 review: draft management can only update an existing row."""

    async def scenario() -> None:
        case = _Case(tmp_path, monkeypatch)
        case.release_quiet.clear()
        path = f"/v1/message-drafts/{case.draft.id}"
        edit = {"text": "Synthetic edited text"}
        async with case.client() as client, asyncio.TaskGroup() as group:
            erasing = group.create_task(case.erase(client))
            try:
                await case.quiet.wait()
                assert (await client.put(path, json=edit)).status_code == 200
                assert (await client.delete(path)).status_code == 200
            finally:
                case.release_quiet.set()
            case.assert_erased(await erasing)
            assert (await client.put(path, json=edit)).status_code == 404
            assert (await client.delete(path)).status_code == 404
        assert case.status() == "absent" and case.sender.calls == []

    asyncio.run(scenario())
