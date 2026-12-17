"""Route registration for the engine and tailnet surfaces.

Every route group is one line of :data:`ROUTE_GROUPS` (task 648): a new group
is its own ``register_*`` in its own module plus that line, never an edit of
:func:`register_routes`.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Response

from maxd import __version__
from maxd.agent.local_time import system_zone
from maxd.api.activity import register_activity
from maxd.api.approvals import register_approvals
from maxd.api.attachments import register_attachments
from maxd.api.auth import (
    API_VERSION,
    require_api_version,
    require_device_token,
    require_local_device,
)
from maxd.api.browser_profile import BrowserProfileActions, register_browser_profile
from maxd.api.browser_profiles import register_browser_profiles
from maxd.api.browser_teach import TEACH_FEATURE, register_browser_teach
from maxd.api.chrome_history import register_chrome_history
from maxd.api.conversations import register_conversations
from maxd.api.devices import (
    register_live_activity_tokens,
    register_proof_key,
    register_push_token,
)
from maxd.api.feed import register_feed
from maxd.api.goals import register_goals, register_local_claude_schedule, register_schedules
from maxd.api.hooks import delete_hook_secret_quietly, register_hooks
from maxd.api.ideas import register_ideas
from maxd.api.library import register_library
from maxd.api.live import register_live_route
from maxd.api.media import register_media
from maxd.api.memory import register_memory
from maxd.api.message_attachments import (
    attachment_limits,
)
from maxd.api.message_drafts import register_message_drafts
from maxd.api.message_routes import (
    register_literal_message_route,
    register_located_message_route,
    register_message_route,
)
from maxd.api.needs_you import register_needs_you
from maxd.api.pairing import register_devices, register_exchange, register_local_pairing
from maxd.api.parts import EngineParts
from maxd.api.permissions import register_permission_request, register_permissions
from maxd.api.policy import register_policy
from maxd.api.privacy import register_privacy
from maxd.api.providers import register_provider_models
from maxd.api.push_preferences import register_push_preferences
from maxd.api.reports import register_reports
from maxd.api.responses import (
    ActiveRunOut,
    ActiveRunState,
    HealthOut,
    StoppedRunsOut,
    VersionOut,
)
from maxd.api.run_artifacts import register_run_artifacts
from maxd.api.run_events import register_run_events
from maxd.api.run_launch import RunLauncher
from maxd.api.run_resume import register_run_resume
from maxd.api.secret_requests import register_secret_requests
from maxd.api.settings import (
    RestartSignal,
    register_claude_choice,
    register_instant_commands,
    register_settings,
)
from maxd.api.skills import register_skills
from maxd.api.turn_location_routes import register_turn_location_route
from maxd.approvals.broker import ApprovalBroker
from maxd.build import ENGINE_BUILD_FILE, read_engine_build
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.activity import ActivityStore
from maxd.store.live_activity_tokens import LiveActivityTokenStore
from maxd.store.media import MediaStore
from maxd.store.policy import PolicyStore
from maxd.store.run_resume import provider_supports_resume
from maxd.store.skills import SkillStore

#: Optional capabilities this engine lists as ``features`` on ``GET
#: /v1/version``. An app reaches a route behind one of them only when its name
#: is listed, so adding such a route needs no API version bump once MaxKit's
#: guarded-routes.json names it (docs/architecture/guarded-routes.md). The
#: contract gate reads these names with ``ast``: keep this a literal tuple.
#: ``live_remote_input``: the live socket takes the owner's
#: pointer, wheel and key batches for a held run, and the finish-step
#: take-over. An app sends them only when this name is listed.
#: ``browser_profiles``: the profile routes for Max's own Chrome (task 556).
#: ``chrome_sign_in_import``: importing the owner's Chrome sign-ins into
#: Max's own profile, and the sign-in window (task 555).
#: ``run_resume``: ``POST /v1/runs/{run_id}/resume`` resumes a cut-off
#: run; the chat's Resume button shows only when this name is listed
#: and the failure says ``can_resume`` (task 346).
#: ``library``: ``GET /v1/library`` lists the files the owner sent and
#: Max wrote; the apps' Library tab asks only when this name is listed
#: (task 572).
#: ``turn_location``: ``GET`` and ``PUT /v1/turn-location`` (the opt-in) and
#: ``PUT .../located-messages/{id}`` (a message with the phone's approximate
#: location); the iPhone sends one only when this name is listed (task 460).
#: ``chrome_history``: the Privacy screen's own consent tick and manual
#: Chrome history import (task 678).
#: ``feed_generate``: feed prompt card and Generate button (task 659).
#: ``message_drafts``: the draft card's Send, Edit and Discard actions (task 866).
#: ``needs_you``: ``GET /v1/needs-you`` lists what waits on the owner; the apps
#: ask only when this name is listed (task 334).
#: ``push_preferences``: ``GET /v1/push-preferences`` and ``PUT
#: /v1/push-preferences/{kind}`` read and move the four push switches; the
#: Notifications pane asks only when this name is listed (task 334).
VERSION_FEATURES: tuple[str, ...] = (
    "message_edit",
    "attachments",
    "conversation_change",
    "conversation_pinning",
    "schedule_home_chat",
    "claude_model_choice",
    "claude_choice_phone",
    "live_remote_input",
    "browser_profiles",
    "chrome_sign_in_import",
    "scheduler_hold",
    "daily_idea_notifications",
    # ``card_media``: ``GET /v1/media/{media_id}`` serves a card's
    # fetched picture; the app asks only when this name is listed.
    "card_media",
    "data_export",
    "run_resume",
    "activity_run_steps",
    "run_artifacts",
    "permission_request",
    # ``permission_request_all``: POST /v1/permissions/request accepts
    # every grant kind, not only calendar and reminders (task 857);
    # the Mac app asks for the other kinds only when this is listed.
    "permission_request_all",
    "library",
    # ``library_metadata``: items carry title/size/duration (871).
    "library_metadata",
    # ``library_thumbnails``: ``GET /v1/attachments/{id}/thumbnail``
    # serves a downscaled JPEG; the library grid asks only when this
    # name is listed and reads the original otherwise (task 871).
    "library_thumbnails",
    "push_preferences",
    # ``memory_changes``: ``GET /v1/memory-changes`` lists committed
    # MEMORY.md changes; the Recent changes list shows only when this
    # name is listed (task 545).
    "memory_changes",
    "turn_location",
    "chrome_history",
    #: ``provider_models``: ``GET /v1/providers/{provider_id}/models`` lists the
    #: models and efforts the selected provider accepts (task 629).
    "provider_models",
    "feed_generate",
    "message_drafts",
    # ``schedule_run_now``: Run now and the per-schedule run history
    # (task 541).
    "schedule_run_now",
    "needs_you",
    "live_activity",
    # ``never_ask``: ``PATCH /v1/policy/never-ask`` moves the Never ask
    # switch; the apps offer it only when this name is listed (task 830).
    "never_ask",
    # ``schedule_run_now``: Run now and the per-schedule run history
    # (task 541).
    "schedule_run_now",
    # ``report_metrics``: problem reports may carry ``app_metrics`` and
    # ``timing`` chat_open events; an older engine refuses both (task 838).
    "report_metrics",
)


def _register_run_stop_routes(
    protected: APIRouter, launcher: RunLauncher, run_store: RunStore
) -> None:
    """Register the active-runs list and the stop and kill-switch routes."""

    @protected.get("/v1/runs/active")
    def list_active_runs() -> list[ActiveRunOut]:
        # A background memory pass has no row here, as in Activity;
        # stop-all still ends it. Keyed on kind, never on NULL.
        return [
            ActiveRunOut(
                id=run.id,
                conversation_id=run.conversation_id,
                schedule_id=run.schedule_id,
                status=cast(ActiveRunState, run.status),
                created_at=run.created_at,
            )
            for run in run_store.list_in_flight()
            # Kind decides; the conversation check only narrows the
            # response type (a background pass has none to name).
            if run.kind not in ("memory_reflection", "memory_review")
            and run.conversation_id is not None
        ]

    @protected.post("/v1/runs/stop")
    async def stop_all_runs() -> StoppedRunsOut:
        return StoppedRunsOut(stopped=await launcher.stop_all())

    @protected.post("/v1/runs/{run_id}/stop", status_code=204)
    async def stop_run(run_id: str) -> Response:
        outcome = await launcher.stop(run_id, reason="owner")
        if outcome == "unknown":
            raise HTTPException(status_code=404, detail="run not found")
        if outcome == "finished":
            raise HTTPException(status_code=409, detail="This run has already finished.")
        return Response(status_code=204)


def _version_router(
    settings: Settings, approvals: ApprovalBroker, *, teach_enabled: bool, skills_enabled: bool
) -> APIRouter:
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
            # Startup attaches the notifier after the app and both routers exist.
            push_notifier_running=approvals.notify is not None,
            identity_file=True,
            features=[
                *VERSION_FEATURES,
                *([TEACH_FEATURE] if teach_enabled else []),
                *(["skills"] if skills_enabled else []),
            ],
            attachment_limits=attachment_limits(),
        )

    return versioned


@dataclass(frozen=True, slots=True)
class RouteWiring:
    """What a route group registers onto, and the parts it serves."""

    settings: Settings
    app: FastAPI
    tailnet: FastAPI
    parts: EngineParts
    restart: RestartSignal
    public: APIRouter
    protected: APIRouter
    versioned: APIRouter
    resume_supported: bool
    skills: SkillStore | None
    #: Serializes schedule patches with hook secret rotations.
    hook_lock: asyncio.Lock


#: One group of routes, registered onto the wiring's routers.
type RouteGroup = Callable[[RouteWiring], None]


def _conversations(w: RouteWiring) -> None:
    register_conversations(
        w.protected,
        w.parts.conversation_store,
        w.parts.run_store,
        w.parts.attachments,
        chat_deleted=w.parts.chat_deleted,
        resume_supported=w.resume_supported,
        pending_skills=w.skills.pending_references if w.skills is not None else None,
        media_root=w.settings.media_dir,
        erase_gate=w.parts.launcher.erase_gate,
    )


def _skills(w: RouteWiring) -> None:
    if w.skills is not None:
        register_skills(w.protected, w.parts.launcher)
        register_literal_message_route(w.protected, w.parts.launcher, w.parts.attachments)


def _live(w: RouteWiring) -> None:
    for surface in (w.app, w.tailnet):
        parts = w.parts
        register_live_route(
            surface,
            parts.sessions,
            parts.live_hub,
            parts.desktop,
            parts.owner_control,
            parts.launcher.is_active,
            parts.presence,
        )


def _schedules(w: RouteWiring) -> None:
    parts = w.parts
    register_schedules(
        w.protected,
        parts.schedules,
        parts.schedules_changed,
        parts.clock,
        w.settings.provider,
        system_zone,
        lambda schedule_id: delete_hook_secret_quietly(parts.hook_secrets, schedule_id),
        parts.hook_secrets,
        w.hook_lock,
        on_hold_release=parts.launcher.resume_queue,
        run_now=parts.launcher.run_now,
    )


def _hooks(w: RouteWiring) -> None:
    parts = w.parts
    register_hooks(
        w.public,
        w.protected,
        parts.schedules,
        parts.hook_secrets,
        parts.launcher,
        parts.clock,
        w.settings.provider,
        w.hook_lock,
    )


def _activity(w: RouteWiring) -> None:
    database_path = w.settings.database_path
    register_activity(
        w.protected,
        ActivityStore(database_path, w.resume_supported),
        RunStore(database_path),
    )


def _browser_profile(w: RouteWiring) -> None:
    """The Mac's own token only, as browser lessons: a paired phone never
    copies the owner's Chrome sign-ins or opens a window on the Mac."""
    register_browser_profile(
        w.protected,
        BrowserProfileActions(
            w.parts.browser, w.settings.chrome_profile_dir, lesson_open=w.parts.teach.tab_open
        ),
        dependencies=[Depends(require_local_device)],
    )


def _include_routers(w: RouteWiring) -> None:
    """The shared routers on both surfaces; later groups add surface-only routes."""
    for surface in (w.app, w.tailnet):
        surface.include_router(w.public)
        surface.include_router(w.versioned)
        surface.include_router(w.protected)


def _local_claude_schedule(w: RouteWiring) -> None:
    parts = w.parts
    register_local_claude_schedule(
        w.app.router,
        parts.schedules,
        parts.schedules_changed,
        w.settings.provider,
        parts.hook_secrets,
    )


def _exchange(w: RouteWiring) -> None:
    register_exchange(w.app.router, w.parts.pairing, False)
    register_exchange(w.tailnet.router, w.parts.pairing, True)


#: Every route group, in registration order (task 648). The order is the order
#: of ``openapi.json`` and of path matching, so it is kept as it was: a new
#: group is its own ``register_*`` in its own module plus one line here,
#: beside the routes it belongs with. Groups before ``_include_routers`` add
#: to the shared routers; the ones after it are local or per-surface only.
ROUTE_GROUPS: tuple[RouteGroup, ...] = (
    lambda w: register_browser_teach(
        w.protected, w.app.router, w.parts.teach, w.parts.teach_enabled
    ),
    _conversations,
    lambda w: register_message_route(w.protected, w.parts.launcher, w.parts.attachments),
    lambda w: register_message_drafts(
        w.protected, w.settings.database_path, w.parts.launcher.erase_gate
    ),
    lambda w: register_turn_location_route(w.protected, w.settings.database_path),
    lambda w: register_located_message_route(w.protected, w.parts.launcher, w.parts.attachments),
    _skills,
    lambda w: register_run_events(w.protected, w.parts.launcher, w.parts.run_watchers),
    lambda w: register_run_artifacts(w.protected, w.settings),
    lambda w: _register_run_stop_routes(w.protected, w.parts.launcher, w.parts.run_store),
    lambda w: register_run_resume(w.protected, w.parts.launcher),
    _live,
    lambda w: register_approvals(w.protected, w.parts.approval_broker),
    lambda w: register_secret_requests(w.protected, w.parts.secret_broker),
    lambda w: register_goals(w.protected, w.parts.goals),
    _schedules,
    _hooks,
    _activity,
    lambda w: register_feed(w.protected, w.parts.launcher),
    lambda w: register_library(w.protected, w.settings.database_path, w.settings.attachments_dir),
    lambda w: register_needs_you(w.protected, w.settings.database_path),
    lambda w: register_ideas(
        w.protected, w.parts.ideas, w.parts.schedules, w.parts.schedules_changed
    ),
    lambda w: register_memory(
        w.protected,
        w.parts.files,
        w.parts.memory_writer,
        w.settings.database_path,
    ),
    lambda w: register_permissions(w.protected, w.parts.escape_stop),
    lambda w: register_provider_models(w.protected),
    lambda w: register_policy(
        w.protected, PolicyStore(w.settings.database_path), w.parts.approval_broker
    ),
    lambda w: register_push_token(w.protected, w.parts.token_store),
    lambda w: register_live_activity_tokens(
        w.protected, LiveActivityTokenStore(w.settings.database_path)
    ),
    lambda w: register_push_preferences(w.protected, w.settings.database_path),
    lambda w: register_proof_key(w.protected, w.parts.token_store),
    lambda w: register_reports(w.protected, w.settings),
    _browser_profile,
    lambda w: register_privacy(w.protected, w.settings, w.parts),
    lambda w: register_chrome_history(w.protected, w.settings),
    lambda w: register_attachments(w.protected, w.parts.attachments),
    lambda w: register_media(
        w.protected, MediaStore(w.settings.database_path, w.settings.media_dir)
    ),
    lambda w: register_devices(w.protected, w.parts.sessions, w.parts.pairing),
    lambda w: register_instant_commands(w.protected, w.settings, w.parts.run_store, w.restart),
    lambda w: register_claude_choice(w.protected, w.settings, w.parts.run_store, w.restart),
    _include_routers,
    lambda w: register_local_pairing(w.app.router, w.parts.pairing, w.settings.public_url),
    lambda w: register_permission_request(w.app.router, w.parts.escape_stop),
    lambda w: register_settings(w.app.router, w.settings, w.parts.run_store, w.restart),
    _local_claude_schedule,
    lambda w: register_browser_profiles(w.app.router, w.parts.browser),
    _exchange,
)


def register_routes(
    settings: Settings,
    app: FastAPI,
    tailnet: FastAPI,
    parts: EngineParts,
    restart: RestartSignal,
) -> None:
    """Register every route group in :data:`ROUTE_GROUPS`, in order."""
    public = APIRouter()

    @public.get("/v1/health")
    def health() -> HealthOut:
        return HealthOut(status="ok")

    wiring = RouteWiring(
        settings,
        app,
        tailnet,
        parts,
        restart,
        public,
        APIRouter(dependencies=[Depends(require_device_token), Depends(require_api_version)]),
        _version_router(
            settings,
            parts.approval_broker,
            teach_enabled=parts.teach_enabled,
            skills_enabled=parts.launcher.skills_enabled,
        ),
        provider_supports_resume(settings.provider),
        SkillStore(settings.database_path) if parts.launcher.skills_enabled else None,
        asyncio.Lock(),
    )
    for group in ROUTE_GROUPS:
        group(wiring)
