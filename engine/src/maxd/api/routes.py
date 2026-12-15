"""Route registration for the engine and tailnet surfaces."""

import asyncio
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
from maxd.api.browser_teach import TEACH_FEATURE, register_browser_teach
from maxd.api.conversations import register_conversations
from maxd.api.devices import register_proof_key, register_push_token
from maxd.api.feed import register_feed
from maxd.api.goals import register_goals, register_local_claude_schedule, register_schedules
from maxd.api.hooks import delete_hook_secret_quietly, register_hooks
from maxd.api.ideas import register_ideas
from maxd.api.live import register_live_route
from maxd.api.memory import register_memory
from maxd.api.message_attachments import (
    UNAVAILABLE,
    attachment_limits,
    refuse_unsendable,
    too_large_for_one_message,
)
from maxd.api.not_started import not_started
from maxd.api.pairing import register_devices, register_exchange, register_local_pairing
from maxd.api.parts import EngineParts
from maxd.api.permissions import register_permissions
from maxd.api.policy import register_policy
from maxd.api.privacy import register_privacy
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
from maxd.api.run_artifacts import register_run_artifacts
from maxd.api.run_events import register_run_events
from maxd.api.run_launch import RunLauncher
from maxd.api.run_resume import register_run_resume
from maxd.api.secret_requests import register_secret_requests
from maxd.api.settings import RestartSignal, register_settings
from maxd.api.skills import register_skills
from maxd.attachments.limits import MAX_PER_MESSAGE
from maxd.attachments.message_limits import MessageTooLarge, MessageTooManyPages
from maxd.build import ENGINE_BUILD_FILE, read_engine_build
from maxd.diagnostics.current import request_id_of, write_line
from maxd.diagnostics.lines import AdmitOutcome, RunAdmitted
from maxd.engine_closing import EngineClosing
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.activity import ActivityStore
from maxd.store.attachments import AttachmentStore, AttachmentUnavailable
from maxd.store.chat_queue import MessageIDConflict, existing_message_run, message_id_taken
from maxd.store.message_revise import ChatBusy, MessageNotFound, NotRevisable
from maxd.store.policy import PolicyStore
from maxd.store.run_resume import provider_supports_resume
from maxd.store.skills import SkillStore
from maxd.turn_location import (
    TurnLocation,
    TurnLocationSetting,
    read_turn_location_setting,
    write_turn_location_setting,
)

# One message is at most this many characters; over it the route answers 422.
MAX_MESSAGE_TEXT_LENGTH = 100_000

#: Why a chat refuses a revision: a reply it has in flight owns the chat.
CHAT_BUSY = "This chat has a reply in flight. Stop it first, then change a message."

#: Optional capabilities this engine lists as ``features`` on ``GET
#: /v1/version``. An app reaches a route behind one of them only when its name
#: is listed, so adding such a route needs no API version bump once MaxKit's
#: guarded-routes.json names it (docs/architecture/guarded-routes.md). The
#: contract gate reads these names with ``ast``: keep this a literal tuple.
#: ``live_remote_input``: the live socket takes the owner's
#: pointer, wheel and key batches for a held run, and the finish-step
#: take-over. An app sends them only when this name is listed.
#: ``run_resume``: ``POST /v1/runs/{run_id}/resume`` resumes a cut-off
#: run; the chat's Resume button shows only when this name is listed
#: and the failure says ``can_resume`` (task 346).
VERSION_FEATURES: tuple[str, ...] = (
    "message_edit",
    "attachments",
    "conversation_change",
    "schedule_home_chat",
    "claude_model_choice",
    "live_remote_input",
    "scheduler_hold",
    "data_export",
    "run_resume",
    "activity_run_steps",
    "run_artifacts",
    "turn_location",
)


class MessageText(BaseModel):
    """Body of the idempotent message PUT.

    Unknown fields are refused here too: this route carries no attachments, so
    a client asking to send one must fail loudly rather than have the engine
    answer without the file (docs/composer-attachments.md, "Data").
    """

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_MESSAGE_TEXT_LENGTH)


class LocatedMessageBody(BaseModel):
    """Body of PUT .../located-messages/{id} (task 460).

    Its own route, like the literal one: a field added to the message
    bodies would be a breaking change for a new app on an old engine,
    which refuses unknown fields. The route is guarded by the
    `turn_location` feature, so the phone sends here only when the
    engine lists it.
    """

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_MESSAGE_TEXT_LENGTH)
    location: TurnLocation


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
    location: TurnLocation | None = None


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
            location=location,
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


def _register_literal_message_route(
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


def _register_located_message_route(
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
        return _admit_message(
            launcher,
            attachments,
            MessageInput(conversation_id, body.text, message_id, (), body.location),
            request_id_of(request.headers.get("x-max-request-id")),
        )


def _register_turn_location_route(protected: APIRouter, settings: Settings) -> None:
    """The location opt-in (task 460), behind the `turn_location` feature.

    Either app reads and writes it, so the Mac controls what the iPhone
    attaches; the engine stores it, and no row yet reads as off.
    """

    @protected.get("/v1/turn-location")
    def get_turn_location() -> TurnLocationSetting:
        return read_turn_location_setting(settings.database_path)

    @protected.put("/v1/turn-location")
    def set_turn_location(body: TurnLocationSetting) -> TurnLocationSetting:
        return write_turn_location_setting(settings.database_path, body.enabled)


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


def _version_router(settings: Settings, *, teach_enabled: bool, skills_enabled: bool) -> APIRouter:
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
            push_available=settings.apns_configured,
            features=[
                *VERSION_FEATURES,
                *([TEACH_FEATURE] if teach_enabled else []),
                *(["skills"] if skills_enabled else []),
            ],
            attachment_limits=attachment_limits(),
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
    versioned = _version_router(
        settings,
        teach_enabled=parts.teach_enabled,
        skills_enabled=parts.launcher.skills_enabled,
    )
    register_browser_teach(protected, app.router, parts.teach, parts.teach_enabled)
    attachments = parts.attachments

    resume_supported = provider_supports_resume(settings.provider)
    skills = SkillStore(settings.database_path) if parts.launcher.skills_enabled else None
    register_conversations(
        protected,
        parts.conversation_store,
        parts.run_store,
        attachments,
        chat_deleted=parts.chat_deleted,
        resume_supported=resume_supported,
        pending_skills=skills.pending_references if skills is not None else None,
        erase_gate=parts.launcher.erase_gate,
    )
    _register_message_route(protected, parts.launcher, attachments)
    _register_turn_location_route(protected, settings)
    _register_located_message_route(protected, parts.launcher, attachments)
    if skills is not None:
        register_skills(protected, parts.launcher)
        _register_literal_message_route(protected, parts.launcher, attachments)
    register_run_events(protected, parts.run_store, settings, parts.run_watchers)
    register_run_artifacts(protected, settings)
    _register_run_stop_routes(protected, parts.launcher, parts.run_store)
    register_run_resume(protected, parts.launcher)
    register_live_route(app, parts.sessions, parts.live_hub, parts.desktop, parts.owner_control)
    register_live_route(tailnet, parts.sessions, parts.live_hub, parts.desktop, parts.owner_control)
    register_approvals(protected, parts.approval_broker)
    register_secret_requests(protected, parts.secret_broker)
    register_goals(protected, parts.goals)
    # Serializes schedule patches with hook secret rotations.
    hook_lock = asyncio.Lock()
    register_schedules(
        protected,
        parts.schedules,
        parts.schedules_changed,
        parts.clock,
        settings.provider,
        system_zone,
        lambda schedule_id: delete_hook_secret_quietly(parts.hook_secrets, schedule_id),
        parts.hook_secrets,
        hook_lock,
        on_hold_release=parts.launcher.resume_queue,
    )
    register_hooks(
        public,
        protected,
        parts.schedules,
        parts.hook_secrets,
        parts.launcher,
        parts.clock,
        settings.provider,
        hook_lock,
    )
    register_activity(
        protected,
        ActivityStore(settings.database_path, resume_supported),
        RunStore(settings.database_path),
    )
    register_feed(protected, settings.database_path)
    register_ideas(protected, parts.ideas, parts.schedules, parts.schedules_changed)
    register_memory(protected, parts.files, parts.memory_writer)
    register_permissions(protected)
    register_policy(protected, PolicyStore(settings.database_path), parts.approval_broker)
    register_push_token(protected, parts.token_store)
    register_proof_key(protected, parts.token_store)
    register_reports(protected, settings)
    register_privacy(protected, settings, parts)
    register_attachments(protected, attachments)

    register_devices(protected, parts.sessions, parts.pairing)
    for surface in (app, tailnet):
        surface.include_router(public)
        surface.include_router(versioned)
        surface.include_router(protected)
    register_local_pairing(app.router, parts.pairing, settings.public_url)
    register_settings(app.router, settings, parts.run_store, restart)
    register_local_claude_schedule(
        app.router, parts.schedules, parts.schedules_changed, settings.provider, parts.hook_secrets
    )
    register_exchange(app.router, parts.pairing, False)
    register_exchange(tailnet.router, parts.pairing, True)
