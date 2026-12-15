"""Interactive approvals against the authenticated app and a fake tool provider."""

import asyncio
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.api import create_app
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.presentation import presentation_json
from maxd.approvals.types import (
    Approval,
    ApprovalDetail,
    ApprovalFullTextRow,
    ApprovalOpenRefusal,
    ApprovalPresentation,
    ApprovalRequest,
    ApprovalStatus,
    ApprovalTitleArgs,
)
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import MIGRATIONS, ConversationStore, DeviceTokenStore, RunStore, connect
from maxd.store.approvals import ApprovalStore
from maxd.store.chat_queue import claim_next_chat_message
from maxd.store.device_proof import canonical_proof_bytes, encode_base64url
from maxd.store.goals import ScheduleStore
from maxd.store.migrations import known_count
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import MessageRun, enqueue
from support.approval_fixture import (
    approval_fixture,
    decision_proof,
    enroll_proof_key,
    start_run,
)
from support.waits import HANG_GUARD_SECONDS


async def _pending_approval(client: httpx.AsyncClient) -> dict[str, Any]:
    """The one pending approval, once the gate has opened its card.

    The gate reads the policy off the event loop (task 397), so the
    card opens after the provider starts, not within its first step;
    wait for the row instead of assuming it is already there.
    """
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            rows = (await client.get("/v1/approvals?status=pending&limit=1")).json()
            if rows:
                [approval] = rows
                return cast("dict[str, Any]", approval)
            await asyncio.sleep(0.01)


async def _approval_in(store: ApprovalStore, status: ApprovalStatus) -> Approval:
    """The one approval row in ``status``, once it lands there."""
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (rows := store.list([status], 10)):
            await asyncio.sleep(0.01)
    [approval] = rows
    return approval


async def _loosen_with_proof(
    client: httpx.AsyncClient, path: str, tmp_path: Path
) -> tuple[ec.EllipticCurvePrivateKey, int]:
    """Loosen the conversation with a device proof, as the apps do.

    The fixture phone has no enrolled key, so enroll one for it first.
    """
    private, device_id = enroll_proof_key(client, tmp_path)
    challenge = await client.post("/v1/policy/challenges")
    challenge.raise_for_status()
    payload = challenge.json()
    conversation_id = path.rsplit("/", 1)[-1]
    canonical = canonical_proof_bytes(
        device_id,
        f"conversation:{conversation_id}",
        "ask_risky",
        "full_auto",
        "none",
        "conversation_mode",
        payload["nonce"],
    )
    signature = encode_base64url(private.sign(canonical, ec.ECDSA(hashes.SHA256())))
    loosened = await client.patch(
        path,
        json={
            "approval_mode": "full_auto",
            "proof": {"challenge_id": payload["challenge_id"], "signature": signature},
        },
    )
    assert loosened.is_success, loosened.text
    return private, device_id


@pytest.mark.parametrize("allow", [True, False])
def test_first_decision_wins_and_denial_sticks(tmp_path: Path, allow: bool) -> None:
    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as (client, fake, store, _, _):
            path, run = await start_run(client, "ask_risky")
            await fake.started.wait()
            assert not fake.effects
            approval = await _pending_approval(client)
            assert approval["run_id"] == run and approval["category"] == "send"
            assert approval["categories"] == ["web_browsing", "send"]
            decision_path = f"/v1/approvals/{approval['id']}/decision"
            unauthorized = await client.post(
                decision_path,
                json={"allow": True},
                headers={"X-Max-API": "3", "Authorization": "Bearer invalid"},
            )
            assert unauthorized.status_code == 401
            # A change in the conversation cannot change the run already waiting.
            private, device_id = await _loosen_with_proof(client, path, tmp_path)
            if allow:
                # The loosening enrolled a proof key, so allowing now
                # needs proof too (task 215): the bearer alone is
                # refused and the approval stays pending.
                refused = await client.post(decision_path, json={"allow": allow})
                assert refused.status_code == 403, refused.text
                assert refused.json()["detail"]["code"] == "needs_device_proof"
                proof = await decision_proof(client, private, device_id, approval["id"])
                decision = await client.post(decision_path, json={"allow": allow, "proof": proof})
                expected_kind = "device_proof"
            else:
                # Denying tightens and never needs proof, key or not:
                # the bearer alone decides and the row says so.
                decision = await client.post(decision_path, json={"allow": allow})
                expected_kind = "bearer"
            assert decision.status_code == 200 and isinstance(
                decision.json()["decided_by_device"], int
            )
            assert decision.json()["decided_credential_kind"] == expected_kind
            assert (await client.post(decision_path, json={"allow": not allow})).status_code == 409
            result, again = await fake.results.get()
            assert result.is_error != allow
            if allow:
                assert fake.effects == ["Send reply"] and again is None
            else:
                assert fake.effects == [] and again is not None and again.is_error
                assert "Do not retry" in result.text
            events = await client.get(f"/v1/runs/{run}/events")
            assert (
                "event: approval_requested" in events.text
                and "event: approval_resolved" in events.text
            )
            assert '"categories":["web_browsing","send"]' in events.text
            assert store.list(["pending"], 1) == []
            assert len(store.list(["allowed" if allow else "denied"], 10)) == 1

    asyncio.run(scenario())


def test_a_device_without_a_proof_key_decides_by_bearer(tmp_path: Path) -> None:
    """No enrolled key, no proof needed, and the row says so (task 215)."""

    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as (client, fake, store, _, _):
            await start_run(client, "ask_risky")
            await fake.started.wait()
            approval = await _pending_approval(client)
            decision = await client.post(
                f"/v1/approvals/{approval['id']}/decision", json={"allow": True}
            )
            assert decision.status_code == 200, decision.text
            assert decision.json()["decided_credential_kind"] == "bearer"
            [row] = store.list(["allowed"], 10)
            assert row.decided_credential_kind == "bearer"
            assert row.decided_by_device == decision.json()["decided_by_device"]
            result, _ = await fake.results.get()
            assert not result.is_error and fake.effects == ["Send reply"]

    asyncio.run(scenario())


def test_full_auto_never_creates_an_approval(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as (client, fake, store, _, _):
            await start_run(client, "full_auto")
            result, again = await fake.results.get()
            assert not result.is_error and again is None
            assert fake.effects == ["Send reply"]
            assert store.list(["pending"], 1) == []

    asyncio.run(scenario())


@pytest.mark.parametrize("end", ["timeout", "cancel"])
def test_expiry_and_cancellation_never_apply_the_action(tmp_path: Path, end: str) -> None:
    async def scenario() -> None:
        async with approval_fixture(tmp_path, 0.02 if end == "timeout" else 3) as (
            client,
            fake,
            store,
            tasks,
            _,
        ):
            await start_run(client, "ask_risky")
            await fake.started.wait()
            if end == "cancel":
                # Cancel while the card is waiting, not before it opens:
                # the gate's off-loop read means the provider starting
                # no longer implies the card exists (task 397).
                await _approval_in(store, "pending")
                [task] = tasks
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert fake.results.empty()
            else:
                result, again = await fake.results.get()
                assert result.is_error and again is not None and again.is_error
            approval = await _approval_in(store, "expired")
            assert store.list(["pending"], 10) == []
            refused = await client.post(
                f"/v1/approvals/{approval.id}/decision", json={"allow": True}
            )
            assert refused.status_code == 409 and not fake.effects

    asyncio.run(scenario())


def test_startup_expires_pending_approval_before_interrupted_event(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    create_app(settings, None)
    conversations = ConversationStore(settings.database_path)
    conversation = conversations.create_conversation("Interrupted")
    conversations.update_conversation(conversation.id, None, "ask_risky")
    record = enqueue(
        settings.database_path,
        MessageRun(conversation.id, "fixture", "claude-subscription", "full_auto", None),
    )
    assert record is not None
    approvals = ApprovalStore(settings.database_path)
    pending = approvals.open(
        ApprovalRequest(
            record.id, "browser_act", "send", "Send", {}, categories=("web_browsing", "send")
        )
    )
    assert pending is not None
    create_app(settings, None)
    [expired] = approvals.list(["expired"], 10)
    assert expired.id == pending.id
    events = RunStore(settings.database_path).list_events(record.id, 0)
    assert [row.type for row in events] == ["approval_requested", "approval_resolved", "error"]


def test_listing_returns_the_newest_approvals_first(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    create_app(settings, None)
    conversations = ConversationStore(settings.database_path)
    approvals = ApprovalStore(settings.database_path)
    opened: list[str] = []
    for index in range(3):
        conversation = conversations.create_conversation(f"Chat {index}")
        conversations.update_conversation(conversation.id, None, "ask_risky")
        record = enqueue(
            settings.database_path,
            MessageRun(conversation.id, "fixture", "claude-subscription", "ask_risky", None),
        )
        assert record is not None
        approval = approvals.open(
            ApprovalRequest(
                record.id, "browser_act", "send", "Send", {}, categories=("web_browsing", "send")
            )
        )
        assert approval is not None
        opened.append(approval.id)
    assert [approval.id for approval in approvals.list(["pending"], 2)] == opened[:0:-1]


def test_listing_accepts_a_status_list_in_one_request(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    conversations = ConversationStore(settings.database_path)
    approvals = ApprovalStore(settings.database_path)
    opened: list[str] = []
    for index in range(2):
        conversation = conversations.create_conversation(f"Chat {index}")
        conversations.update_conversation(conversation.id, None, "ask_risky")
        record = enqueue(
            settings.database_path,
            MessageRun(conversation.id, "fixture", "claude-subscription", "ask_risky", None),
        )
        assert record is not None
        approval = approvals.open(
            ApprovalRequest(
                record.id, "browser_act", "send", "Send", {}, categories=("web_browsing", "send")
            )
        )
        assert approval is not None
        opened.append(approval.id)
    with closing(sqlite3.connect(settings.database_path)) as db:
        db.execute("UPDATE approvals SET status='allowed' WHERE id=?", (opened[0],))
        db.commit()
    assert [approval.id for approval in approvals.list(["pending", "allowed"], 10)] == opened[::-1]
    assert [approval.id for approval in approvals.list(["allowed"], 10)] == [opened[0]]
    assert approvals.list([], 10) == []
    client = cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )
    with client:
        rows: list[dict[str, Any]] = client.get(
            "/v1/approvals?status=pending&status=allowed&limit=10"
        ).json()
        assert [row["id"] for row in rows] == opened[::-1]
        only_allowed: list[dict[str, Any]] = client.get(
            "/v1/approvals?status=allowed&limit=10"
        ).json()
        assert [row["id"] for row in only_allowed] == [opened[0]]
        still_pending: list[dict[str, Any]] = client.get("/v1/approvals?limit=10").json()
        assert [row["id"] for row in still_pending] == [opened[1]]


def test_listing_sends_full_text_only_to_a_declaring_client(tmp_path: Path) -> None:
    """Task 361: the capability header decides whole text or excerpt."""
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    conversations = ConversationStore(settings.database_path)
    conversation = conversations.create_conversation("Memory")
    record = enqueue(
        settings.database_path,
        MessageRun(conversation.id, "fixture", "claude-subscription", "ask_risky", None),
    )
    assert record is not None
    long_text = "Always answer in Turkish.\n" * 40
    presentation = ApprovalPresentation(
        "memory_append",
        ApprovalTitleArgs(file="MEMORY.md"),
        "memory",
        (ApprovalDetail("Text", long_text[:279] + "…"),),
        (ApprovalFullTextRow("Text", long_text),),
    )
    approval = ApprovalStore(settings.database_path).open(
        ApprovalRequest(
            record.id,
            "memory_append",
            "memory",
            "Memory",
            {"presentation": presentation_json(presentation)},
            categories=("memory",),
            title_key="memory_append",
            title_args=presentation.title_args,
            icon="memory",
            details=presentation.details,
            full_text=presentation.full_text,
        )
    )
    assert approval is not None
    client = cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )
    with client:
        [old] = client.get("/v1/approvals?status=pending").json()
        assert "full_text" not in old
        assert old["details"][0]["kind"] == "detail"
        assert len(old["details"][0]["value"]) <= 280
        assert old["details"][0]["value"].endswith("…")
        [new] = client.get(
            "/v1/approvals?status=pending",
            headers={"X-Max-Capabilities": "approval-full-text"},
        ).json()
        assert new["full_text"] == [{"label": "Text", "value": long_text, "sensitive": False}]
        assert new["details"] == old["details"]


def test_listing_names_the_chat_or_scheduled_job(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    conversations = ConversationStore(settings.database_path)
    approvals = ApprovalStore(settings.database_path)
    chat = conversations.create_conversation("Trip plan")
    conversations.update_conversation(chat.id, None, "ask_risky")
    chat_run = enqueue(
        settings.database_path,
        MessageRun(chat.id, "Plan the trip", "claude-subscription", "ask_risky", None),
    )
    assert chat_run is not None
    chat_approval = approvals.open(
        ApprovalRequest(
            chat_run.id,
            "browser_act",
            "send",
            "Send the plan",
            {},
            categories=("web_browsing", "send"),
        )
    )
    assert chat_approval is not None
    at = datetime.fromisoformat("2026-12-10T09:00:00Z")
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt="Summarize", kind="once", run_at=at, approval_mode="ask_risky"),
        datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
    )
    scheduled_run = enqueue(
        settings.database_path,
        MessageRun(None, schedule.prompt, schedule.provider, "ask_risky", DueSlot(schedule, at)),
    )
    assert scheduled_run is not None
    # Stored queued in its home chat (task 566); claim it first.
    claimed = claim_next_chat_message(
        settings.database_path, scheduled_run.require_conversation_id()
    )
    assert claimed is not None and claimed.id == scheduled_run.id
    scheduled_approval = approvals.open(
        ApprovalRequest(
            scheduled_run.id,
            "browser_act",
            "send",
            "Send the summary",
            {},
            categories=("web_browsing", "send"),
        )
    )
    assert scheduled_approval is not None
    client = cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )
    with client:
        rows: list[dict[str, Any]] = client.get("/v1/approvals?status=pending&limit=10").json()
    by_id: dict[str, dict[str, Any]] = {row["id"]: row for row in rows}
    chat_row = by_id[chat_approval.id]
    assert chat_row["conversation_id"] == chat.id
    assert chat_row["conversation_title"] == "Trip plan"
    assert chat_row["schedule_id"] is None
    scheduled_row = by_id[scheduled_approval.id]
    assert scheduled_row["conversation_id"] == scheduled_run.conversation_id
    assert scheduled_row["conversation_title"] == "Summarize"
    assert scheduled_row["schedule_id"] == schedule.id


def test_approval_schema_upgrade_preserves_conversations_and_runs(tmp_path: Path) -> None:
    before_approvals = 4
    settings = Settings(data_dir=tmp_path)
    with closing(connect(settings.database_path)) as db, db:
        db.executescript(";\n".join(MIGRATIONS[:before_approvals]))
        db.execute(f"PRAGMA user_version={before_approvals}")
        db.execute("INSERT INTO conversations VALUES ('fixture', 'old title', 'old stamp')")
        db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at)"
            " VALUES ('r1', 'fixture', 'done', 'old stamp')"
        )
    create_app(settings, None)
    with closing(sqlite3.connect(settings.database_path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (known_count(),)
        assert db.execute("SELECT title, approval_mode FROM conversations").fetchall() == [
            ("old title", "full_auto")
        ]
        assert db.execute("SELECT id, status FROM runs").fetchall() == [("r1", "done")]
        assert db.execute("SELECT COUNT(*) FROM approvals").fetchone() == (0,)


def test_soul_approval_expires_as_a_permit_when_the_run_token_is_revoked(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        create_app(settings, None)
        conversations = ConversationStore(settings.database_path)
        conversation = conversations.create_conversation("SOUL test")
        conversations.update_conversation(conversation.id, None, "ask_risky")
        record = enqueue(
            settings.database_path,
            MessageRun(conversation.id, "fixture", "claude-subscription", "full_auto", None),
        )
        assert record is not None
        run = RunContext(
            record.id,
            record.approval_mode,
            None,
            record.require_conversation_id(),
            ConversationTaint(False),
        )
        store = ApprovalStore(settings.database_path)
        tokens = RunTokens()
        token = tokens.mint(run)
        broker = ApprovalBroker(store, 2)
        gate = ApprovalGate(broker, tokens, PolicyStore(settings.database_path))
        device_store = DeviceTokenStore(settings.database_path)
        device_id = device_store.device_id(device_store.create_device_token("fixture"))
        assert device_id is not None
        waiting = asyncio.Event()

        async def decide() -> bool:
            waiting.set()
            decision = await gate.check(
                run, "memory_write", ToolTarget("", "memory_write", name="soul")
            )
            assert decision.refusal("not allowed") is None
            tokens.revoke(token)
            return decision.refusal("not allowed") is not None

        task = asyncio.create_task(decide())
        await waiting.wait()
        pending = await _approval_in(store, "pending")
        assert pending.category == "system_settings"
        assert pending.categories == ("memory", "system_settings")
        assert broker.decide(pending.id, True, device_id, None) is not None
        assert await task

    asyncio.run(scenario())


@pytest.mark.parametrize("allow", [True, False])
def test_a_decision_landing_while_the_card_opens_is_not_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, allow: bool
) -> None:
    """Regression found in review of task 397: the card opens in a
    thread, so its pending row was visible through the API before
    the broker registered its waiter, and a decision landing in
    that window was refused as no longer pending. Hold the open
    after its commit, decide once, and the decision must take."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        create_app(settings, None)
        conversations = ConversationStore(settings.database_path)
        conversation = conversations.create_conversation("Opening race")
        conversations.update_conversation(conversation.id, None, "ask_risky")
        record = enqueue(
            settings.database_path,
            MessageRun(conversation.id, "fixture", "claude-subscription", "ask_risky", None),
        )
        assert record is not None
        store = ApprovalStore(settings.database_path)
        broker = ApprovalBroker(store, HANG_GUARD_SECONDS)
        device_store = DeviceTokenStore(settings.database_path)
        device_id = device_store.device_id(device_store.create_device_token("fixture"))
        assert device_id is not None
        committed = threading.Event()
        release = threading.Event()
        # The broker opens through ``try_open`` so it can report why no
        # card opened (task 424); holding ``open`` would hold nothing
        # and this test would wait on an event nobody sets.
        real_try_open = ApprovalStore.try_open

        def slow_try_open(
            opening_store: ApprovalStore,
            request: ApprovalRequest,
            approval_id: str | None = None,
        ) -> tuple[Approval | None, ApprovalOpenRefusal | None]:
            result = real_try_open(opening_store, request, approval_id)
            committed.set()
            release.wait(HANG_GUARD_SECONDS)
            return result

        monkeypatch.setattr(ApprovalStore, "try_open", slow_try_open)
        task = asyncio.create_task(
            broker.request(
                ApprovalRequest(record.id, "browser_act", "send", "Send", {}, categories=("send",))
            )
        )
        try:
            # The wait itself is bounded, so a broken hold fails this
            # test instead of leaving a thread blocked past the guard.
            opened = await asyncio.wait_for(
                asyncio.to_thread(committed.wait, HANG_GUARD_SECONDS),
                HANG_GUARD_SECONDS,
            )
            assert opened
            [pending] = store.list(["pending"], 1)
            decided = broker.decide(pending.id, allow, device_id, None)
            assert decided is not None
            assert decided.status == ("allowed" if allow else "denied")
            # The first decision wins even while the card is opening.
            assert broker.decide(pending.id, not allow, device_id, None) is None
        finally:
            release.set()
        answer = await asyncio.wait_for(task, HANG_GUARD_SECONDS)
        assert answer.resolution == ("allowed" if allow else "denied")

    asyncio.run(scenario())
