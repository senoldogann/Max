"""Device-authenticated conversation routes."""

from typing import Annotated, Self

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from maxd.api.messages import message_responses
from maxd.api.responses import ConversationOut, MessageOut
from maxd.schedules.models import ApprovalMode
from maxd.store import ConversationStore, RunStore
from maxd.store.conversation_text import display_title
from maxd.store.conversations import ConversationSummary


class CreateConversationBody(BaseModel):
    """Body of POST /v1/conversations."""

    title: str | None = None


class ConversationQuery(BaseModel):
    """Optional conversation search."""

    query: str | None = None


class ConversationPatchBody(BaseModel):
    """Body of PATCH /v1/conversations/{id}: a new name, a new approval mode, or both.

    The name is trimmed before its length is checked.
    """

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=120)
    approval_mode: ApprovalMode | None = None

    @model_validator(mode="after")
    def _one_change(self) -> Self:
        if self.title is None and self.approval_mode is None:
            raise ValueError("send title, approval_mode or both")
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
    )


def register_conversations(
    protected: APIRouter, conversations: ConversationStore, runs: RunStore
) -> None:
    """Register conversation and message-listing routes."""

    @protected.post("/v1/conversations", status_code=201)
    def create_conversation(body: CreateConversationBody) -> ConversationOut:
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
        )

    @protected.get("/v1/conversations")
    def list_conversations(filters: Annotated[ConversationQuery, Query()]) -> list[ConversationOut]:
        return [_response(summary) for summary in conversations.list_conversations(filters.query)]

    @protected.patch("/v1/conversations/{conversation_id}")
    def update_conversation(conversation_id: str, body: ConversationPatchBody) -> ConversationOut:
        summary = conversations.update_conversation(conversation_id, body.title, body.approval_mode)
        if summary is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return _response(summary)

    @protected.get("/v1/conversations/{conversation_id}/messages")
    def list_messages(conversation_id: str) -> list[MessageOut]:
        conversation = conversations.get_conversation(conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return message_responses(conversations, runs, conversation)
