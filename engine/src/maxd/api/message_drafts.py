"""Owner actions on message draft cards (task 866): Send.

Send uses the existing gated ``messages_send`` handler: the card tap is the
approval, while a Block on Send or Mac control still refuses before Messages
is touched. Edit and Discard follow in the stacked slice.
"""

import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_categories import action_categories, blocked_reason
from maxd.agent.tools.messages import MessagesTools
from maxd.messages.sender import AppleScriptSender
from maxd.messages.store import ChatDatabase
from maxd.response_model import ResponseModel
from maxd.store.message_drafts import DraftStatus, MessageDraft, MessageDraftStore
from maxd.store.policy import PolicyCorruptError, PolicyStore


class MessageDraftOut(ResponseModel):
    """A draft card's current state after an owner action."""

    id: str
    to: str
    text: str
    status: DraftStatus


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


def _out(draft: MessageDraft) -> MessageDraftOut:
    return MessageDraftOut(id=draft.id, to=draft.recipient, text=draft.text, status=draft.status)


def _pending(store: MessageDraftStore, draft_id: str) -> MessageDraft:
    draft = store.get(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="message draft not found")
    if draft.status != "pending":
        raise HTTPException(status_code=409, detail=f"This draft is already {draft.status}.")
    return draft


def register_message_drafts(router: APIRouter, database_path: Path) -> None:
    """Mount the message draft card actions on the protected router."""
    store = MessageDraftStore(database_path)
    tools = MessagesTools(
        _CardApprovedGate(PolicyStore(database_path)),
        ChatDatabase(),
        AppleScriptSender(),
    )
    lock = asyncio.Lock()

    @router.post("/v1/message-drafts/{draft_id}/send")
    async def send_message_draft(draft_id: str) -> MessageDraftOut:
        async with lock:
            draft = _pending(store, draft_id)
            run = RunContext(
                draft.run_id, "full_auto", None, draft.conversation_id, ConversationTaint(False)
            )
            result = await tools.send(run, {"to": draft.recipient, "text": draft.text})
            if result.is_error:
                raise HTTPException(status_code=409, detail=result.text)
            sent = store.mark_sent(draft_id)
            if sent is None:
                raise HTTPException(status_code=409, detail="This draft is no longer pending.")
            return _out(sent)
