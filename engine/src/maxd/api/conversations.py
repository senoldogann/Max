"""Device-authenticated conversation routes."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from maxd.api.auth import require_device_token
from maxd.api.messages import message_responses
from maxd.api.not_started import erasing_refusal
from maxd.api.responses import ConversationChangeOut, ConversationOut, MessageOut
from maxd.erase_gate import EraseGate
from maxd.schedules.models import ApprovalMode, ProofBody
from maxd.store import ConversationStore, RunStore
from maxd.store.attachments import AttachmentStore
from maxd.store.conversation_change import conversation_change_token
from maxd.store.conversation_delete import delete_conversation as delete_conversation_rows
from maxd.store.conversation_text import display_title
from maxd.store.conversations import ConversationSummary
from maxd.store.device_proof import DeviceProof, DeviceProofError

_LOG = logging.getLogger(__name__)


class CreateConversationBody(BaseModel):
    """Body of POST /v1/conversations."""

    title: str | None = None


class ConversationQuery(BaseModel):
    """Optional conversation search."""

    query: str | None = None


class ConversationPatchBody(BaseModel):
    """Body of PATCH /v1/conversations/{id}: a new name, a new approval mode, or both.

    The name is trimmed before its length is checked. Ask Risky to Full
    Auto is a loosening (``docs/device-proof.md`` section 4): it carries
    a proof and no other change.
    """

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=120)
    approval_mode: ApprovalMode | None = None
    proof: ProofBody | None = None
    pinned: bool | None = Field(default=None, strict=True)

    @model_validator(mode="after")
    def _one_change(self) -> Self:
        if self.pinned is not None:
            if self.title is not None or self.approval_mode is not None or self.proof is not None:
                raise ValueError("pinning must be a separate change")
        elif self.title is None and self.approval_mode is None:
            raise ValueError("send title, approval_mode or pinned")
        return self


def _response(summary: ConversationSummary) -> ConversationOut:
    return ConversationOut(
        id=summary.id,
        title=summary.title,
        created_at=summary.created_at,
        approval_mode=summary.approval_mode,
        origin=summary.origin,
        title_kind=summary.title_kind,
        display_title=summary.display_title,
        last_message_at=summary.last_message_at,
        preview=summary.preview,
        preview_kind=summary.preview_kind,
        tainted=summary.tainted,
        pinned=True if summary.pinned else None,
    )


def _apply_patch(
    conversations: ConversationStore,
    conversation_id: str,
    body: ConversationPatchBody,
    device_id: int,
) -> ConversationOut:
    """Apply a conversation PATCH, proving a loosening; maps failures."""
    if body.pinned is not None:
        summary = conversations.set_pinned(conversation_id, body.pinned)
        if summary is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return _response(summary)
    proof = (
        DeviceProof(device_id, body.proof.challenge_id, body.proof.signature)
        if body.proof is not None
        else None
    )
    try:
        summary = conversations.update_conversation_with_proof(
            conversation_id, body.title, body.approval_mode, proof
        )
    except DeviceProofError as error:
        # Every proof failure answers the same 403; the reason goes
        # only to the structured log, never to the client.
        _LOG.info("conversation_proof_rejected", extra={"reason": str(error)})
        raise HTTPException(
            status_code=403,
            detail={
                "code": "needs_device_proof",
                "error": "Loosening this chat needs proof on this device.",
            },
        ) from None
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail="A loosening changes only the approval mode.",
        ) from None
    if summary is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    return _response(summary)


def register_conversations(
    protected: APIRouter,
    conversations: ConversationStore,
    runs: RunStore,
    attachments: AttachmentStore,
    chat_deleted: Callable[[str], Awaitable[None]] | None = None,
    resume_supported: bool = True,
    *,
    pending_skills: Callable[[str], Mapping[str, str]] | None = None,
    media_root: Path | None = None,
    erase_gate: EraseGate | None = None,
) -> None:
    """Register conversation and message-listing routes.

    ``resume_supported`` is false under a provider that cannot resume a
    cut-off run, so no failure offers a resume (task 333).
    ``media_root`` is where stored card pictures live, so deleting a
    chat deletes the pictures only its cards referenced (task 626).
    While ``erase_gate`` is up no chat is created, so none survives the
    erase empty (recheck-386-r2).
    """

    @protected.post("/v1/conversations", status_code=201)
    def create_conversation(body: CreateConversationBody) -> ConversationOut:
        if erase_gate is not None and erase_gate.up:
            raise erasing_refusal()
        conversation = conversations.create_conversation(body.title)
        return ConversationOut(
            id=conversation.id,
            title=conversation.title,
            created_at=conversation.created_at,
            approval_mode=conversation.approval_mode,
            origin=conversation.origin,
            title_kind=conversation.title_kind,
            display_title=display_title(conversation.title, None),
            last_message_at=None,
            preview=None,
            tainted=False,
        )

    @protected.get("/v1/conversations")
    def list_conversations(filters: Annotated[ConversationQuery, Query()]) -> list[ConversationOut]:
        return [_response(summary) for summary in conversations.list_conversations(filters.query)]

    @protected.get("/v1/conversations/{conversation_id}")
    def get_conversation(conversation_id: str) -> ConversationOut:
        summary = conversations.get_conversation_summary(conversation_id)
        if summary is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return _response(summary)

    @protected.patch("/v1/conversations/{conversation_id}")
    def update_conversation(
        conversation_id: str,
        body: ConversationPatchBody,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> ConversationOut:
        return _apply_patch(conversations, conversation_id, body, device_id)

    @protected.get("/v1/conversations/{conversation_id}/change")
    def get_conversation_change(conversation_id: str) -> ConversationChangeOut:
        token = conversation_change_token(conversations.database_path, conversation_id)
        if token is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return ConversationChangeOut(change_token=token)

    @protected.delete(
        "/v1/conversations/{conversation_id}",
        status_code=204,
        responses={
            404: {"description": "No conversation has this id."},
            409: {"description": "The chat has a queued or running run; stop it first."},
        },
    )
    async def delete_conversation(conversation_id: str) -> Response:
        # The SQLite delete runs in a thread: on the event loop, write-lock
        # contention could stall the whole daemon (review-424-r4).
        result = await asyncio.to_thread(
            delete_conversation_rows,
            conversations.database_path,
            attachments.root,
            conversation_id,
            media_root,
        )
        if result == "missing":
            raise HTTPException(status_code=404, detail="conversation not found")
        if result == "active":
            raise HTTPException(
                status_code=409,
                detail="This chat has a run in flight. Stop it first, then delete the chat.",
            )
        if chat_deleted is not None:
            # The chat's background shell jobs die with it (review-424-r3).
            await chat_deleted(conversation_id)
        return Response(status_code=204)

    @protected.get("/v1/conversations/{conversation_id}/messages")
    def list_messages(conversation_id: str) -> list[MessageOut]:
        conversation = conversations.get_conversation(conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return message_responses(
            conversations,
            runs,
            conversation,
            attachments.by_message(conversation_id),
            resume_supported,
            pending_skills=pending_skills,
        )
