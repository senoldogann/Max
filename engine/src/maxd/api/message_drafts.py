"""Owner actions on message draft cards (task 866): Send, Edit and Discard.

Send uses the existing gated ``messages_send`` handler: the card tap is the
approval, while a Block on Send or Mac control still refuses before Messages
is touched. Edit changes a pending draft's text; Discard closes it.
"""

import asyncio
import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_categories import action_categories, blocked_reason
from maxd.agent.tools.messages import MAX_SEND_CHARS, MessagesTools
from maxd.api.not_started import ERASE_IN_PROGRESS, ERASING_MESSAGE
from maxd.engine_closing import EngineErasing
from maxd.erase_gate import EraseGate
from maxd.messages.logic import Recipient, text_refusal
from maxd.messages.sender import AppleScriptSender, MessageSender
from maxd.messages.store import ChatDatabase
from maxd.response_model import ResponseModel
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.message_drafts import (
    DraftAction,
    DraftConflict,
    MessageDraft,
    MessageDraftStore,
    SendOutcome,
    draft_revision,
)
from maxd.store.policy import PolicyCorruptError, PolicyStore

logger = logging.getLogger(__name__)

DraftStatusOut = Literal["pending", "sent", "discarded", "sending", "delivery_unknown"]


class MessageDraftOut(ResponseModel):
    """A draft card's current state after an owner action."""

    id: str
    to: str
    text: str
    status: DraftStatusOut
    revision: str = Field(
        default="", description="Opaque revision of the recipient, text and update stamp."
    )


class MessageDraftEditBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_SEND_CHARS)


class MessageDraftSendBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: str


class _CardApprovedGate:
    """The owner's tap on Send is the approval; policy Blocks still refuse."""

    def __init__(self, policy: PolicyStore) -> None:
        self._policy = policy

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        if tool != "messages_send":
            return GateDecision(False, "Only messages_send can run from a draft card.")
        categories, _, _ = action_categories(tool, target, run.taint.is_set())
        try:
            policy = await asyncio.to_thread(self._policy.read)
        except PolicyCorruptError:
            return GateDecision(False, "The permission policy is unreadable, so this is blocked.")
        for category in categories:
            if policy.choice_for(category) in ("block", "invalid"):
                return GateDecision(False, blocked_reason(category))
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _out(draft: MessageDraft, status: DraftStatusOut) -> MessageDraftOut:
    return MessageDraftOut(
        id=draft.id,
        to=draft.recipient,
        text=draft.text,
        status=status,
        revision=draft_revision(draft),
    )


async def _admit(
    store: MessageDraftStore,
    draft_id: str,
    action: DraftAction,
    *,
    text: str | None = None,
    claim: str | None = None,
    revision: str | None = None,
) -> MessageDraft:
    try:
        draft = await asyncio.to_thread(
            store.admit, draft_id, action, text, claim, revision=revision
        )
    except DraftConflict as error:
        raise HTTPException(409, detail={"code": str(error)}) from None
    if draft is None:
        raise HTTPException(status_code=404, detail="message draft not found")
    return draft


@dataclass(slots=True)
class _DraftSender:
    """Check the erase gate at dispatch, after the current policy was read."""

    base: MessageSender
    erase_gate: EraseGate
    started: bool = field(init=False, default=False)

    async def send(self, recipient: Recipient, text: str) -> None:
        self.erase_gate.refuse()
        self.started = True
        await self.base.send(recipient, text)


async def _await_send(job: asyncio.Task[MessageDraftOut], sender: _DraftSender) -> MessageDraftOut:
    try:
        return await asyncio.shield(job)
    except asyncio.CancelledError:
        # No await between checking entry and cancelling. Once the adapter
        # owns delivery, let its normal timeout and durable settle run.
        if not sender.started:
            job.cancel()
        while not job.done():
            try:
                await asyncio.shield(job)
            except asyncio.CancelledError:
                continue
            except Exception:
                # The shield relayed the settled job's failure.
                break
        if not job.cancelled() and (failure := job.exception()) is not None:
            fields = (
                {"status_code": failure.status_code}
                if isinstance(failure, HTTPException)
                else {"failure_type": type(failure).__name__}
            )
            logger.warning("draft_send_failed_after_cancellation", extra=fields)
        raise


def _register_draft_management(router: APIRouter, store: MessageDraftStore) -> None:
    @router.get("/v1/message-drafts/{draft_id}")
    async def get_message_draft(draft_id: str) -> MessageDraftOut:
        draft = await asyncio.to_thread(store.get, draft_id)
        if draft is None:
            raise HTTPException(status_code=404, detail="message draft not found")
        return _out(draft, draft.status)

    @router.put("/v1/message-drafts/{draft_id}")
    async def edit_message_draft(draft_id: str, body: MessageDraftEditBody) -> MessageDraftOut:
        if refusal := text_refusal(body.text):
            raise HTTPException(status_code=422, detail=refusal)
        return _out(await _admit(store, draft_id, "pending", text=body.text), "pending")

    @router.delete("/v1/message-drafts/{draft_id}")
    async def discard_message_draft(draft_id: str) -> MessageDraftOut:
        return _out(await _admit(store, draft_id, "discarded"), "discarded")


def _draft_send(
    store: MessageDraftStore, erase_gate: EraseGate
) -> Callable[[str, str, _DraftSender], Coroutine[object, object, MessageDraftOut]]:
    policy_gate = _CardApprovedGate(PolicyStore(store.database_path))
    reader = ChatDatabase()

    async def send(draft_id: str, revision: str, sender: _DraftSender) -> MessageDraftOut:
        tools = MessagesTools(policy_gate, reader, sender)
        erase_gate.refuse()
        claim = uuid4().hex
        admitting = asyncio.create_task(
            _admit(store, draft_id, "sending", claim=claim, revision=revision)
        )
        try:
            draft = await asyncio.shield(admitting)
        except asyncio.CancelledError:
            # SQLite may still commit in its worker, but delivery has not started.
            await admitting
            await asyncio.to_thread(store.settle, draft_id, claim, "pending")
            raise
        outcome: SendOutcome = "delivery_unknown"
        try:
            tainted = await asyncio.to_thread(
                ConversationTaintStore(store.database_path).is_tainted, draft.conversation_id
            )
            run = RunContext(
                draft.run_id, "full_auto", None, draft.conversation_id, ConversationTaint(tainted)
            )
            result = await tools.send(run, {"to": draft.recipient, "text": draft.text})
            if not sender.started:
                erase_gate.refuse()
            if result.error_code in ("timeout", "other"):
                raise HTTPException(409, detail={"code": "draft_delivery_unknown"})
            if result.is_error:
                outcome = "pending"
                raise HTTPException(status_code=409, detail=result.text)
            outcome = "sent"
        except (EngineErasing, asyncio.CancelledError):
            if not sender.started:
                outcome = "pending"
            raise
        finally:
            write = asyncio.to_thread(store.settle, draft_id, claim, outcome)
            settling = asyncio.create_task(write)
            try:
                settled = await asyncio.shield(settling)
            except asyncio.CancelledError:
                await settling
                raise
        if not settled:
            raise HTTPException(409, detail={"code": "draft_delivery_unknown"})
        return _out(draft, "sent")

    return send


def register_message_drafts(router: APIRouter, database_path: Path, erase_gate: EraseGate) -> None:
    """Mount the message draft card actions on the protected router."""
    store = MessageDraftStore(database_path)
    _register_draft_management(router, store)
    send = _draft_send(store, erase_gate)
    dispatcher = AppleScriptSender()

    @router.post("/v1/message-drafts/{draft_id}/send")
    async def send_message_draft(draft_id: str, body: MessageDraftSendBody) -> MessageDraftOut:
        try:
            with erase_gate.draft_send():
                sender = _DraftSender(dispatcher, erase_gate)
                sending = asyncio.create_task(send(draft_id, body.revision, sender))
                return await _await_send(sending, sender)
        except EngineErasing:
            raise HTTPException(
                409, detail={"code": ERASE_IN_PROGRESS, "error": ERASING_MESSAGE}
            ) from None
