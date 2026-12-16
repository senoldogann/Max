"""Owner actions on message draft cards (task 866): Send, Edit and Discard.

Send uses the existing gated ``messages_send`` handler: the card tap is the
approval, while a Block on Send or Mac control still refuses before Messages
is touched. Edit changes a pending draft's text; Discard closes it.
"""

import asyncio
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_categories import action_categories, blocked_reason
from maxd.agent.tools.messages import MAX_SEND_CHARS, MessagesTools
from maxd.messages.logic import text_refusal
from maxd.messages.sender import AppleScriptSender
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


def register_message_drafts(router: APIRouter, database_path: Path) -> None:
    """Mount the message draft card actions on the protected router."""
    store = MessageDraftStore(database_path)
    tools = MessagesTools(
        _CardApprovedGate(PolicyStore(database_path)),
        ChatDatabase(),
        AppleScriptSender(),
    )

    @router.get("/v1/message-drafts/{draft_id}")
    async def get_message_draft(draft_id: str) -> MessageDraftOut:
        draft = await asyncio.to_thread(store.get, draft_id)
        if draft is None:
            raise HTTPException(status_code=404, detail="message draft not found")
        return _out(draft, draft.status)

    @router.post("/v1/message-drafts/{draft_id}/send")
    async def send_message_draft(draft_id: str, body: MessageDraftSendBody) -> MessageDraftOut:
        claim = uuid4().hex
        admitting = asyncio.create_task(
            _admit(store, draft_id, "sending", claim=claim, revision=body.revision)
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
                ConversationTaintStore(database_path).is_tainted, draft.conversation_id
            )
            run = RunContext(
                draft.run_id, "full_auto", None, draft.conversation_id, ConversationTaint(tainted)
            )
            result = await tools.send(run, {"to": draft.recipient, "text": draft.text})
            if result.error_code in ("timeout", "other"):
                raise HTTPException(409, detail={"code": "draft_delivery_unknown"})
            if result.is_error:
                outcome = "pending"
                raise HTTPException(status_code=409, detail=result.text)
            outcome = "sent"
        finally:
            write = asyncio.to_thread(store.settle, draft_id, claim, outcome)
            settled = await asyncio.shield(write)
        if not settled:
            raise HTTPException(409, detail={"code": "draft_delivery_unknown"})
        return _out(draft, "sent")

    @router.put("/v1/message-drafts/{draft_id}")
    async def edit_message_draft(draft_id: str, body: MessageDraftEditBody) -> MessageDraftOut:
        if refusal := text_refusal(body.text):
            raise HTTPException(status_code=422, detail=refusal)
        return _out(await _admit(store, draft_id, "pending", text=body.text), "pending")

    @router.delete("/v1/message-drafts/{draft_id}")
    async def discard_message_draft(draft_id: str) -> MessageDraftOut:
        return _out(await _admit(store, draft_id, "discarded"), "discarded")
