"""Device-authenticated conversation routes."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from maxd.api.messages import message_responses
from maxd.api.responses import ConversationOut, MessageOut
from maxd.store import ConversationStore, RunStore
from maxd.store.conversation_text import display_title
from maxd.store.conversations import ConversationSummary


class CreateConversationBody(BaseModel):
    """Body of POST /v1/conversations."""

    title: str | None = None


class ConversationQuery(BaseModel):
    """Optional conversation search."""

    query: str | None = None


class RenameConversationBody(BaseModel):
    """Trim the new name before validating its length."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=120)


def _response(summary: ConversationSummary) -> ConversationOut:
    return ConversationOut(
        id=summary.id,
        title=summary.title,
        created_at=summary.created_at,
        display_title=summary.display_title,
        last_message_at=summary.last_message_at,
        preview=summary.preview,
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
            display_title=display_title(conversation.title, None),
            last_message_at=None,
            preview=None,
        )

    @protected.get("/v1/conversations")
    def list_conversations(filters: Annotated[ConversationQuery, Query()]) -> list[ConversationOut]:
        return [_response(summary) for summary in conversations.list_conversations(filters.query)]

    @protected.patch("/v1/conversations/{conversation_id}")
    def rename_conversation(conversation_id: str, body: RenameConversationBody) -> ConversationOut:
        summary = conversations.rename_conversation(conversation_id, body.title)
        if summary is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return _response(summary)

    @protected.get("/v1/conversations/{conversation_id}/messages")
    def list_messages(conversation_id: str) -> list[MessageOut]:
        if conversations.get_conversation(conversation_id) is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return message_responses(conversations, runs, conversation_id)
