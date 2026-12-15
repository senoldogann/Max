"""The chat message routes: send, put, edit, regenerate and the literal send.

Split from :mod:`maxd.api.routes` (task 648), which lists this module's
registration as one line of its route groups.
"""

from dataclasses import dataclass
from typing import Self, cast

from fastapi import APIRouter, HTTPException, Request
from pydantic import UUID4, BaseModel, ConfigDict, Field, model_validator

from maxd.api.message_attachments import (
    UNAVAILABLE,
    refuse_unsendable,
    too_large_for_one_message,
)
from maxd.api.not_started import not_started
from maxd.api.responses import ChatRunState, CreatedRun
from maxd.api.run_launch import RunLauncher
from maxd.attachments.limits import MAX_PER_MESSAGE
from maxd.attachments.message_limits import MessageTooLarge, MessageTooManyPages
from maxd.diagnostics.current import request_id_of, write_line
from maxd.diagnostics.lines import AdmitOutcome, RunAdmitted
from maxd.engine_closing import EngineClosing
from maxd.store import RunStore
from maxd.store.attachments import AttachmentStore, AttachmentUnavailable
from maxd.store.chat_queue import MessageIDConflict, existing_message_run, message_id_taken
from maxd.store.message_revise import ChatBusy, MessageNotFound, NotRevisable

# One message is at most this many characters; over it the route answers 422.
MAX_MESSAGE_TEXT_LENGTH = 100_000

#: Why a chat refuses a revision: a reply it has in flight owns the chat.
CHAT_BUSY = "This chat has a reply in flight. Stop it first, then change a message."


class MessageText(BaseModel):
    """Body of the idempotent message PUT.

    Unknown fields are refused here too: this route carries no attachments, so
    a client asking to send one must fail loudly rather than have the engine
    answer without the file (docs/composer-attachments.md, "Data").
    """

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_MESSAGE_TEXT_LENGTH)


class CreateMessageBody(BaseModel):
    """Body of POST /v1/conversations/{id}/messages.

    ``text`` may be empty when the message carries attachments: the files
    are the message. Unknown fields are refused, so an engine that does not
    know ``attachment_ids`` fails loudly instead of answering without the
    file (docs/composer-attachments.md, "Data").
    """

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=0, max_length=MAX_MESSAGE_TEXT_LENGTH)
    message_id: UUID4 | None = None
    attachment_ids: list[UUID4] = Field(default_factory=list, max_length=MAX_PER_MESSAGE)

    @model_validator(mode="after")
    def _has_content(self) -> Self:
        if not self.text.strip() and not self.attachment_ids:
            raise ValueError("Send text or an attachment.")
        if len(set(self.attachment_ids)) != len(self.attachment_ids):
            raise ValueError("An attachment is listed twice.")
        return self


@dataclass(frozen=True, slots=True)
class MessageInput:
    """One owner message as the route received it."""

    conversation_id: str
    text: str
    message_id: UUID4 | None
    attachment_ids: tuple[str, ...]


def _admitted_line(
    request_id: str | None, run_id: str, state: ChatRunState | None, replayed: bool
) -> None:
    """One line per admission: the request id and the run it resolved to.

    The join is made here, where both are in scope, so a send that was queued
    or replayed still leads to its run from the app's own id.
    """
    if request_id is None:
        return
    outcome: AdmitOutcome = "created"
    if replayed:
        outcome = "replayed"
    elif state == "queued":
        outcome = "queued"
    write_line(RunAdmitted(request_id, run_id, outcome))


def _created_run(launcher: RunLauncher, run_id: str) -> CreatedRun:
    """The answer both a send and a revision give: the run and its state."""
    run = RunStore(launcher.settings.database_path).get_run(run_id)
    state = cast(ChatRunState, run.status) if run else None
    return CreatedRun(
        run_id=run_id, run_state=state, steered_into=run.steered_into if run else None
    )


def _admit_message(
    launcher: RunLauncher,
    attachments: AttachmentStore,
    message: MessageInput,
    request_id: str | None,
    *,
    literal: bool = False,
) -> CreatedRun:
    message_hex = message.message_id.hex if message.message_id else None
    database_path = launcher.settings.database_path
    # A retry of a stored message finds its files already claimed by it: the
    # claim transaction decides replay or conflict, so the pre-check is skipped.
    if not message_id_taken(database_path, message_hex):
        refuse_unsendable(
            attachments,
            launcher.settings.provider,
            message.conversation_id,
            message.attachment_ids,
        )
    try:
        replayed = (
            existing_message_run(database_path, message.conversation_id, message.text, message_hex)
            is not None
        )
        run_id = launcher.interactive(
            message.conversation_id,
            message.text,
            message_hex,
            message.attachment_ids,
            literal=literal,
        )
    except EngineClosing as error:
        raise not_started(error) from None
    except MessageIDConflict:
        raise HTTPException(status_code=409, detail="message id already used") from None
    except AttachmentUnavailable:
        raise HTTPException(status_code=422, detail=UNAVAILABLE) from None
    except (MessageTooLarge, MessageTooManyPages) as error:
        raise too_large_for_one_message(error) from None
    if run_id is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    created = _created_run(launcher, run_id)
    _admitted_line(request_id, run_id, created.run_state, replayed)
    return created


def _revised_message(
    launcher: RunLauncher, conversation_id: str, message_id: UUID4, text: str | None
) -> CreatedRun:
    """Cut the chat back to one message and start its answer.

    ``text`` is an edit of the owner's message; ``None`` asks the same turn
    again. Each refusal the store raises answers with the API's own words.
    """
    try:
        run_id = launcher.revise(conversation_id, message_id.hex, text)
    except EngineClosing as error:
        raise not_started(error) from None
    except ChatBusy:
        raise HTTPException(status_code=409, detail=CHAT_BUSY) from None
    except NotRevisable as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except MessageNotFound:
        raise HTTPException(status_code=404, detail="message not found") from None
    if run_id is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    return _created_run(launcher, run_id)


def register_message_route(
    protected: APIRouter, launcher: RunLauncher, attachments: AttachmentStore
) -> None:
    @protected.post("/v1/conversations/{conversation_id}/messages", status_code=201)
    async def create_message(
        conversation_id: str, body: CreateMessageBody, request: Request
    ) -> CreatedRun:
        return _admit_message(
            launcher,
            attachments,
            MessageInput(
                conversation_id,
                body.text,
                body.message_id,
                tuple(str(attachment_id) for attachment_id in body.attachment_ids),
            ),
            request_id_of(request.headers.get("x-max-request-id")),
        )

    @protected.put("/v1/conversations/{conversation_id}/messages/{message_id}", status_code=201)
    async def put_message(
        conversation_id: str, message_id: UUID4, body: MessageText, request: Request
    ) -> CreatedRun:
        # Distinct route so rollback between discovery and retry cannot submit
        # a duplicate to the older POST handler that ignores message_id.
        return _admit_message(
            launcher,
            attachments,
            MessageInput(conversation_id, body.text, message_id, ()),
            request_id_of(request.headers.get("x-max-request-id")),
        )

    @protected.post(
        "/v1/conversations/{conversation_id}/messages/{message_id}/edit", status_code=201
    )
    async def edit_message(
        conversation_id: str, message_id: UUID4, body: MessageText
    ) -> CreatedRun:
        return _revised_message(launcher, conversation_id, message_id, body.text)

    @protected.post(
        "/v1/conversations/{conversation_id}/messages/{message_id}/regenerate",
        status_code=201,
    )
    async def regenerate_message(conversation_id: str, message_id: UUID4) -> CreatedRun:
        return _revised_message(launcher, conversation_id, message_id, None)


def register_literal_message_route(
    protected: APIRouter, launcher: RunLauncher, attachments: AttachmentStore
) -> None:
    @protected.put(
        "/v1/conversations/{conversation_id}/literal-messages/{message_id}", status_code=201
    )
    async def put_literal_message(
        conversation_id: str, message_id: UUID4, body: MessageText, request: Request
    ) -> CreatedRun:
        # Distinct route: a rollback to an engine without the slash envelope
        # refuses instead of falling through to that engine's text endpoint.
        return _admit_message(
            launcher,
            attachments,
            MessageInput(conversation_id, body.text, message_id, ()),
            request_id_of(request.headers.get("x-max-request-id")),
            literal=True,
        )
