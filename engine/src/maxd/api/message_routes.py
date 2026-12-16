"""The chat message routes: send, put, edit, regenerate, the literal send and the located send.

Split from :mod:`maxd.api.routes` (task 648), which lists this module's
registration as one line of its route groups. The bodies they take live in
:mod:`maxd.api.message_bodies`.
"""

from dataclasses import dataclass
from typing import cast

from fastapi import APIRouter, HTTPException, Request
from pydantic import UUID4

from maxd.agent.instant.admission import MessageSource
from maxd.api.message_attachments import (
    refuse_unsendable,
    too_large_for_one_message,
    unavailable_error,
)
from maxd.api.message_bodies import (
    CreateMessageBody,
    LocatedMessageBody,
    MessageText,
    PutMessageBody,
    reply_target,
)
from maxd.api.not_started import not_started
from maxd.api.responses import (
    ChatRunState,
    CreatedRun,
)
from maxd.api.run_launch import RunLauncher
from maxd.attachments.message_limits import MessageTooLarge, MessageTooManyPages
from maxd.diagnostics.current import request_id_of, write_line
from maxd.diagnostics.lines import AdmitOutcome, RunAdmitted
from maxd.engine_closing import EngineClosing
from maxd.reply_to import ReplyTarget
from maxd.store import RunStore
from maxd.store.attachments import AttachmentStore, AttachmentUnavailable
from maxd.store.chat_queue import (
    ChatAdmission,
    MessageIDConflict,
    admit_chat_message,
    existing_message_run,
    message_id_taken,
)
from maxd.store.message_revise import ChatBusy, MessageNotFound, NotRevisable
from maxd.store.reply_targets import ReplyTargetInvalid
from maxd.turn_location import TurnLocation, read_turn_location_setting

#: Why a chat refuses a revision: a reply it has in flight owns the chat.
CHAT_BUSY = "This chat has a reply in flight. Stop it first, then change a message."


@dataclass(frozen=True, slots=True)
class MessageInput:
    """One owner message as the route received it."""

    conversation_id: str
    text: str
    message_id: UUID4 | None
    attachment_ids: tuple[str, ...]
    reply_to: ReplyTarget | None = None
    location: TurnLocation | None = None
    source: MessageSource | None = None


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


def _write_message(
    launcher: RunLauncher, attachments: AttachmentStore, message: MessageInput
) -> ChatAdmission | None:
    message_hex = message.message_id.hex if message.message_id else None
    database_path = launcher.settings.database_path
    # The engine holds the opt-in, so it also enforces it: a location
    # that arrives while it is off is dropped, never stored. A retry of
    # a stored message keeps its location, so the replay still matches.
    location = message.location
    if (
        location is not None
        and not read_turn_location_setting(database_path).enabled
        and not message_id_taken(database_path, message_hex)
    ):
        location = None
    # A retry of a stored message finds its files already claimed by it: the
    # claim transaction decides replay or conflict, so the pre-check is skipped.
    if not message_id_taken(database_path, message_hex):
        refuse_unsendable(
            attachments,
            launcher.settings.provider,
            message.conversation_id,
            message.attachment_ids,
        )
    return admit_chat_message(
        database_path,
        message.conversation_id,
        message.text,
        launcher.settings.provider,
        message_hex,
        message.attachment_ids,
        reply_to=message.reply_to,
        location=location,
        source=message.source,
    )


async def _admit_message(
    launcher: RunLauncher,
    attachments: AttachmentStore,
    message: MessageInput,
    request_id: str | None,
    *,
    literal: bool = False,
) -> CreatedRun:
    replayed = False

    def commit() -> ChatAdmission | None:
        nonlocal replayed
        database_path = launcher.settings.database_path
        message_hex = message.message_id.hex if message.message_id else None
        replayed = (
            existing_message_run(
                database_path, message.conversation_id, message.text, message_hex, message.reply_to
            )
            is not None
        )
        return _write_message(launcher, attachments, message)

    try:
        run_id = await launcher.submit_message(
            message.conversation_id, commit, release_replay=not literal
        )
    except EngineClosing as error:
        raise not_started(error) from None
    except MessageIDConflict:
        raise HTTPException(status_code=409, detail="message id already used") from None
    except AttachmentUnavailable:
        raise unavailable_error() from None
    except ReplyTargetInvalid as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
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
        return await _admit_message(
            launcher,
            attachments,
            MessageInput(
                conversation_id,
                body.text,
                body.message_id,
                tuple(str(attachment_id) for attachment_id in body.attachment_ids),
                reply_target(body.reply_to),
                source=body.source,
            ),
            request_id_of(request.headers.get("x-max-request-id")),
        )

    @protected.put("/v1/conversations/{conversation_id}/messages/{message_id}", status_code=201)
    async def put_message(
        conversation_id: str, message_id: UUID4, body: PutMessageBody, request: Request
    ) -> CreatedRun:
        # Distinct route so rollback between discovery and retry cannot submit
        # a duplicate to the older POST handler that ignores message_id.
        return await _admit_message(
            launcher,
            attachments,
            MessageInput(
                conversation_id,
                body.text,
                message_id,
                (),
                reply_target(body.reply_to),
                source=body.source,
            ),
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
        return await _admit_message(
            launcher,
            attachments,
            MessageInput(conversation_id, body.text, message_id, ()),
            request_id_of(request.headers.get("x-max-request-id")),
            literal=True,
        )


def register_located_message_route(
    protected: APIRouter, launcher: RunLauncher, attachments: AttachmentStore
) -> None:
    @protected.put(
        "/v1/conversations/{conversation_id}/located-messages/{message_id}", status_code=201
    )
    async def put_located_message(
        conversation_id: str, message_id: UUID4, body: LocatedMessageBody, request: Request
    ) -> CreatedRun:
        # Distinct route: an engine without the location field refuses
        # instead of answering as if no location was attached.
        return await _admit_message(
            launcher,
            attachments,
            MessageInput(
                conversation_id,
                body.text,
                message_id,
                (),
                reply_target(body.reply_to),
                body.location,
            ),
            request_id_of(request.headers.get("x-max-request-id")),
        )
