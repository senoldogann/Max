"""Route registration for the engine and tailnet surfaces."""

from dataclasses import dataclass
from typing import Self, cast

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from pydantic import UUID4, BaseModel, ConfigDict, Field, model_validator

from maxd import __version__
from maxd.agent.local_time import system_zone
from maxd.api.activity import register_activity
from maxd.api.approvals import register_approvals
from maxd.api.attachments import register_attachments
from maxd.api.auth import API_VERSION, require_api_version, require_device_token
from maxd.api.conversations import register_conversations
from maxd.api.devices import register_proof_key, register_push_token
from maxd.api.feed import register_feed
from maxd.api.goals import register_goals, register_schedules
from maxd.api.ideas import register_ideas
from maxd.api.live import register_live_route
from maxd.api.memory import register_memory
from maxd.api.pairing import register_devices, register_exchange, register_local_pairing
from maxd.api.parts import EngineParts
from maxd.api.permissions import register_permissions
from maxd.api.policy import register_policy
from maxd.api.reports import register_reports
from maxd.api.responses import (
    ActiveRunOut,
    ActiveRunState,
    ChatRunState,
    CreatedRun,
    HealthOut,
    StoppedRunsOut,
    VersionOut,
)
from maxd.api.run_events import register_run_events
from maxd.api.run_launch import RunLauncher
from maxd.api.settings import RestartSignal, register_settings
from maxd.attachments.limits import MAX_PER_MESSAGE
from maxd.attachments.support import attachment_rejection
from maxd.build import ENGINE_BUILD_FILE, read_engine_build
from maxd.diagnostics.current import request_id_of, write_line
from maxd.diagnostics.lines import AdmitOutcome, RunAdmitted
from maxd.engine_closing import EngineClosing
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.activity import ActivityStore
from maxd.store.attachments import AttachmentStore, AttachmentUnavailable
from maxd.store.chat_queue import MessageIDConflict, existing_message_run
from maxd.store.policy import PolicyStore

# One message is at most this many characters; over it the route answers 422.
MAX_MESSAGE_TEXT_LENGTH = 100_000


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


def _attachments_problem(
    store: AttachmentStore, launcher: RunLauncher, message: MessageInput
) -> None:
    """Refuse attachments this chat cannot claim or this provider cannot read.

    Both checks run before the run is created, so a refused message starts
    nothing and stores nothing. The claim itself is checked again inside the
    message's own transaction.
    """
    if not message.attachment_ids:
        return
    try:
        records = store.claimable(message.conversation_id, message.attachment_ids)
    except AttachmentUnavailable:
        raise HTTPException(status_code=422, detail="This attachment is not available.") from None
    rejection = attachment_rejection(launcher.settings.provider, [row.kind for row in records])
    if rejection is not None:
        raise HTTPException(status_code=422, detail=rejection)


def _admit_message(
    launcher: RunLauncher,
    attachments: AttachmentStore,
    message: MessageInput,
    request_id: str | None,
) -> CreatedRun:
    _attachments_problem(attachments, launcher, message)
    try:
        message_hex = message.message_id.hex if message.message_id else None
        replayed = (
            existing_message_run(
                launcher.settings.database_path,
                message.conversation_id,
                message.text,
                message_hex,
            )
            is not None
        )
        run_id = launcher.interactive(
            message.conversation_id, message.text, message_hex, message.attachment_ids
        )
    except EngineClosing:
        raise HTTPException(status_code=503, detail="engine is stopping") from None
    except MessageIDConflict:
        raise HTTPException(status_code=409, detail="message id already used") from None
    except AttachmentUnavailable:
        raise HTTPException(status_code=422, detail="This attachment is not available.") from None
    if run_id is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    run = RunStore(launcher.settings.database_path).get_run(run_id)
    state = cast(ChatRunState, run.status) if run else None
    _admitted_line(request_id, run_id, state, replayed)
    return CreatedRun(run_id=run_id, run_state=state)


def _register_message_route(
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


def _register_run_stop_routes(
    protected: APIRouter, launcher: RunLauncher, run_store: RunStore
) -> None:
    """Register the active-runs list and the stop and kill-switch routes."""

    @protected.get("/v1/runs/active")
    def list_active_runs() -> list[ActiveRunOut]:
        return [
            ActiveRunOut(
                id=run.id,
                conversation_id=run.conversation_id,
                schedule_id=run.schedule_id,
                status=cast(ActiveRunState, run.status),
                created_at=run.created_at,
            )
            for run in run_store.list_in_flight()
        ]

    @protected.post("/v1/runs/stop")
    async def stop_all_runs() -> StoppedRunsOut:
        return StoppedRunsOut(stopped=await launcher.stop_all())

    @protected.post("/v1/runs/{run_id}/stop", status_code=204)
    async def stop_run(run_id: str) -> Response:
        outcome = await launcher.stop(run_id)
        if outcome == "unknown":
            raise HTTPException(status_code=404, detail="run not found")
        if outcome == "finished":
            raise HTTPException(status_code=409, detail="This run has already finished.")
        return Response(status_code=204)


def _version_router() -> APIRouter:
    # Version discovery stays reachable for an older app (so it can be
    # told to update), but still device-authenticated as before.
    versioned = APIRouter(dependencies=[Depends(require_device_token)])
    engine_build = read_engine_build(ENGINE_BUILD_FILE)

    @versioned.get("/v1/version")
    def version() -> VersionOut:
        return VersionOut(
            api_version=API_VERSION,
            engine_version=__version__,
            engine_build=engine_build,
            chat_queue=True,
            features=["attachments"],
        )

    return versioned


def register_routes(
    settings: Settings,
    app: FastAPI,
    tailnet: FastAPI,
    parts: EngineParts,
    restart: RestartSignal,
) -> None:
    public = APIRouter()

    @public.get("/v1/health")
    def health() -> HealthOut:
        return HealthOut(status="ok")

    protected = APIRouter(
        dependencies=[Depends(require_device_token), Depends(require_api_version)]
    )
    versioned = _version_router()
    attachments = parts.attachments

    register_conversations(protected, parts.conversation_store, parts.run_store, attachments)
    _register_message_route(protected, parts.launcher, attachments)
    register_run_events(protected, parts.run_store, settings)
    _register_run_stop_routes(protected, parts.launcher, parts.run_store)
    register_live_route(app, parts.sessions, parts.live_hub, parts.desktop, parts.owner_control)
    register_live_route(tailnet, parts.sessions, parts.live_hub, parts.desktop, parts.owner_control)
    register_approvals(protected, parts.approval_broker)
    register_goals(protected, parts.goals)
    register_schedules(
        protected,
        parts.schedules,
        parts.schedules_changed,
        parts.clock,
        settings.provider,
        system_zone,
    )
    register_activity(protected, ActivityStore(settings.database_path))
    register_feed(protected, settings.database_path)
    register_ideas(protected, parts.ideas, parts.schedules, parts.schedules_changed)
    register_memory(protected, parts.files)
    register_permissions(protected)
    register_policy(protected, PolicyStore(settings.database_path), parts.approval_broker)
    register_push_token(protected, parts.token_store)
    register_proof_key(protected, parts.token_store)
    register_reports(protected, settings)
    register_attachments(protected, attachments)

    register_devices(protected, parts.sessions, parts.pairing)
    for surface in (app, tailnet):
        surface.include_router(public)
        surface.include_router(versioned)
        surface.include_router(protected)
    register_local_pairing(app.router, parts.pairing, settings.public_url)
    register_settings(app.router, settings, parts.run_store, restart)
    register_exchange(app.router, parts.pairing, False)
    register_exchange(tailnet.router, parts.pairing, True)
