"""Typed API response models.

Every route returns one of these Pydantic models instead of a plain dict,
so ``scripts/generate_openapi.py`` produces named schemas the Swift client
can generate models from. The run event union is discriminated on ``type``;
the SSE route references it in its OpenAPI description.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from maxd.api.approval_events import (
    ApprovalRequestedEvent,
    ApprovalResolvedEvent,
    StepRefusedEvent,
)
from maxd.api.diagnostic_codes import ToolStepKind
from maxd.api.reply_out import ReplyToOut
from maxd.attachments.records import AttachmentKind
from maxd.engine_message_copy import EngineMessageKind
from maxd.json_types import JsonObject
from maxd.live.help import HelpKind, HelpStatus
from maxd.providers.base import ErrorCode
from maxd.response_model import ResponseModel
from maxd.rich_items import MessageItem, SkillProposalCard
from maxd.run_error_detail import RunErrorDetail, error_detail
from maxd.schedules.models import ApprovalMode
from maxd.secret_requests.types import SecretKind, SecretResolution
from maxd.store.conversations import ConversationOrigin, ConversationTitleKind
from maxd.tool_steps import ToolStepOutcome, ToolStepReason
from maxd.turn_location import TurnLocation


class ConversationOut(ResponseModel):
    """One conversation, as returned by the conversation routes."""

    id: str
    title: str | None
    created_at: str
    display_title: str | None
    last_message_at: str | None
    preview: str | None
    approval_mode: ApprovalMode
    #: ``chat`` for the owner's own conversations, ``scheduled`` for the
    #: conversation a scheduled slot created. Derived from the runs.
    origin: ConversationOrigin
    title_kind: ConversationTitleKind
    #: Untrusted text (a web page, a web search, another app's window) has
    #: entered this conversation, so memory writes ask (task 319). It never
    #: clears. Additive: older apps ignore it, and the apps do not read
    #: it yet. maxd always sends it, so the schema marks it required
    #: (``ResponseModel``, task 530).
    tainted: bool = False
    pinned: bool | None = Field(default=None, exclude_if=lambda value: value is None)
    preview_kind: EngineMessageKind | None = Field(
        default=None, exclude_if=lambda kind: kind is None
    )


class ConversationChangeOut(BaseModel):
    """The change token of one conversation, for the live-update poll.

    Opaque: a client records it and reloads the conversation when a
    later token differs. It moves when a message lands and when a run
    is claimed or finishes, so the bubble, the typing state and the
    reply each show within one poll of the other device's action.
    """

    change_token: str


class MessageFailureOut(ResponseModel):
    """The error that ended the run a user message started, when it left no reply.

    ``can_resume`` says the run was cut off and the owner may resume it
    through ``POST /v1/runs/{run_id}/resume`` (task 333); additive, and
    false for every failure an older engine would have shown.
    """

    code: ErrorCode
    message: str
    error_detail: RunErrorDetail | None = None
    can_resume: bool = False


ChatRunState = Literal["queued", "running", "done", "error"]
ActiveRunState = Literal["queued", "running"]


class MessageAttachmentOut(BaseModel):
    """One stored file a message carries.

    ``width`` and ``height`` are set for an image and null for a PDF, a text
    file or a video (task 574), which have no dimensions the engine reads.
    """

    id: str
    kind: AttachmentKind
    name: str
    byte_size: int
    width: int | None
    height: int | None


class TurnLocationOut(ResponseModel):
    """The approximate location a turn carried, as the apps read it (task 460).

    A separate model from :class:`maxd.turn_location.TurnLocation`, which a
    request body reads: a response model is never read from a request.
    """

    latitude: float
    longitude: float
    accuracy_m: float | None


def location_out(location: TurnLocation | None) -> TurnLocationOut | None:
    """The response form of a stored location, or ``None`` for none."""
    if location is None:
        return None
    return TurnLocationOut(
        latitude=location.latitude, longitude=location.longitude, accuracy_m=location.accuracy_m
    )


class MessageOut(ResponseModel):
    """One message, as returned by the message routes.

    ``failure`` is set on a user message whose run ended in error before an
    assistant message was stored, so the chat can say why no reply came.
    """

    id: str
    conversation_id: str
    role: str
    text: str
    created_at: str
    failure: MessageFailureOut | None
    run_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    run_state: ChatRunState | None = Field(default=None, exclude_if=lambda value: value is None)
    #: The running run this message steered instead of starting its own
    #: reply (task 340); omitted unless the message was steered.
    steered_into: str | None = Field(default=None, exclude_if=lambda value: value is None)
    text_kind: EngineMessageKind | None = Field(default=None, exclude_if=lambda kind: kind is None)
    #: The envelope version and the typed items of an assistant reply. Both
    #: are omitted for a plain text message, so an old app reads the same
    #: bytes it reads today.
    items_schema: int | None = Field(default=None, exclude_if=lambda value: value is None)
    items: list[MessageItem] | None = Field(default=None, exclude_if=lambda value: value is None)
    #: The files the message carries, empty when it has none.
    attachments: list[MessageAttachmentOut] = Field(default_factory=list)
    #: ``scheduled_event`` on a scheduled run's user turn in its home
    #: chat (task 566), omitted on every other message, so an old app
    #: reads the same bytes. An open field gated by the
    #: ``schedule_home_chat`` version feature, like
    #: ``ScheduleOut.conversation_id``.
    kind: Literal["scheduled_event"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    #: Additive, so it leaves the legacy items discriminator untouched. Only
    #: the owner message for a run with an active proposal carries this card.
    skill_proposal: SkillProposalCard | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    #: The message, card or option this owner message replies to, resolved
    #: (task 641); omitted unless the message is a reply.
    reply_to: ReplyToOut | None = Field(default=None, exclude_if=lambda value: value is None)
    #: The phone's approximate location this turn carried (task 460),
    #: omitted on every message sent without one, so an old app reads
    #: the same bytes. Behind the `turn_location` version feature.
    location: TurnLocationOut | None = Field(default=None, exclude_if=lambda value: value is None)


class CreatedRun(BaseModel):
    """The run started by posting a message."""

    run_id: str
    run_state: ChatRunState | None = Field(default=None, exclude_if=lambda value: value is None)
    #: Set when the message already steered the running run it joined
    #: (task 340) by the time this answer was read; omitted otherwise.
    steered_into: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ActiveRunOut(BaseModel):
    """One in-flight run, as returned by ``GET /v1/runs/active``."""

    id: str
    conversation_id: str
    schedule_id: str | None
    created_at: str
    status: ActiveRunState


class StoppedRunsOut(BaseModel):
    """The runs ``POST /v1/runs/stop`` stopped."""

    stopped: list[str]


class AttachmentLimitsOut(ResponseModel):
    """The composer attachment limits this engine enforces.

    The apps read these instead of keeping their own copy, so a limit changes
    with the engine alone (docs/composer-attachments.md, "Limits"). Sizes are
    bytes; ``text_suffixes`` are lowercased with their dot.
    """

    max_per_message: int
    #: The non-video files of one message, together; videos total apart
    #: against ``video_max_bytes`` (task 574).
    max_message_bytes: int
    max_message_pdf_pages: int
    max_upload_bytes: int
    image_max_edge_px: int
    image_max_bytes: int
    image_media_types: list[str]
    pdf_max_bytes: int
    pdf_max_pages: int
    text_max_bytes: int
    text_suffixes: list[str]
    #: A video's size, and the media types one is stored as (task 574).
    #: The defaults keep the fields additive: an app built against an
    #: engine without them reads no video support instead of failing.
    video_max_bytes: int = 0
    video_media_types: list[str] = Field(default_factory=list)


class VersionOut(ResponseModel):
    """The engine and API versions.

    ``engine_build`` identifies the exact installed engine source; it is null in a
    development checkout, which has no build id. ``push_available`` is whether
    this Mac is configured for APNs (key id, team id and topic set); the key
    itself is checked once at startup, and a bad key still logs
    ``push_disabled``. The apps ask for notification permission only when it
    is true, so a Mac that sends no pushes says so instead of asking. The
    engine always sends it; the field carries a schema default only so that
    adding it is compatible with an app built against an engine without it.
    ``identity_file`` is the same shape: true when this engine serves
    IDENTITY.md beside SOUL.md and MEMORY.md, so a newer app never asks an
    older engine for a document it does not have (task 540).
    ``features`` names the optional route families this engine has, so an app
    reaches one of those routes only when its name is listed and hides the
    action on a Mac that has not updated; an engine that predates it omits it.
    ``attachment_limits`` is set when ``features`` lists ``attachments``.
    ``conversation_change`` there says the engine serves
    ``GET /v1/conversations/{id}/change``, so a device polls it only when the
    name is listed and never reads an older engine's unknown route as a
    deleted chat.
    """

    api_version: int
    engine_version: str
    engine_build: str | None
    chat_queue: bool
    push_available: bool = False
    identity_file: bool = False
    features: list[str] | None = Field(default=None, exclude_if=lambda value: value is None)
    attachment_limits: AttachmentLimitsOut | None = None
    goal_hierarchy: bool = True
    #: The message POST and PUT take ``reply_to`` (task 641). An app sends
    #: it only when this is true: an older engine refuses unknown fields.
    reply_to: bool = True
    #: The message POST and PUT take ``source`` (task 691), gated as
    #: ``reply_to`` is: an app sends it only when this is true.
    message_source: bool = True
    #: The decision POST takes ``always_allow_site`` (task 246). An app sends
    #: it only when this is true: an older engine refuses unknown fields.
    always_allow_site: bool = True
    #: The schedule create takes ``id``, the client's intent id, so a retry
    #: answers the schedule it made (task 761). An app sends it only when this
    #: is true: an older engine refuses unknown fields.
    schedule_create_id: bool = True


class HealthOut(BaseModel):
    """The engine health check."""

    status: str


class CopiedFileOut(ResponseModel):
    """One file a sign-in import copied: its name and size, never contents."""

    name: str
    byte_size: int


class ChromeImportOut(ResponseModel):
    """What importing the owner's Chrome sign-ins did.

    ``readable_cookies`` is how many cookies Max's Chrome could read
    back from the profile after the copy — the check that ends the
    import. Cookie values are never part of it.
    """

    source_profile: str
    readable_cookies: int
    copied: list[CopiedFileOut]
    staging_left: str | None = None


class SignInWindowOut(ResponseModel):
    """Whether the sign-in window's Chrome took Max's profile.

    ``opened`` is true only once that Chrome holds the profile; when the
    bounded wait for its lock runs out, ``opened`` is false and ``reason``
    names why (``window_hold_timeout``) instead of claiming a window that
    may never have started (task 555, PR #418 follow-up).
    """

    opened: bool
    reason: str | None = None


class TextDeltaEvent(BaseModel):
    """A piece of the assistant reply text."""

    type: Literal["text_delta"]
    text: str
    #: Start a new candidate instead of appending to the previous one.
    starts_turn: bool = Field(default=False, exclude_if=lambda value: not value)


class ToolCallEvent(BaseModel):
    """A request from the model to call a tool.

    ``id`` is the provider's call id; the tool result must echo it back.
    Stored events omit ``arguments_json`` when there are none, so it has a
    default; the wire always carries it (``null`` when absent), so the
    published schema marks it required.
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    type: Literal["tool_call"]
    id: str
    name: str
    arguments_json: str | None = None
    #: The sub-agent that made the call (1, 2, ... by start order) and its
    #: nesting (task 547); absent for the main agent's calls.
    agent: int | None = Field(default=None, exclude_if=lambda value: value is None)
    depth: int | None = Field(default=None, exclude_if=lambda value: value is None)


class UsageEvent(BaseModel):
    """Token usage; either count may be unknown.

    Without ``agent`` it is the run's usage so far, every agent counted.
    With ``agent`` it is what that one sub-agent used, reported when it
    handed back (task 547); the run's total already includes it.
    """

    type: Literal["usage"]
    input_tokens: int | None
    output_tokens: int | None
    agent: int | None = Field(default=None, exclude_if=lambda value: value is None)
    depth: int | None = Field(default=None, exclude_if=lambda value: value is None)
    fresh_input_tokens: int | None = Field(default=None, exclude_if=lambda value: value is None)
    cache_read_tokens: int | None = Field(default=None, exclude_if=lambda value: value is None)
    cache_creation_tokens: int | None = Field(default=None, exclude_if=lambda value: value is None)
    num_turns: int | None = Field(default=None, exclude_if=lambda value: value is None)


class DoneEvent(BaseModel):
    """The run finished successfully; no more events follow."""

    type: Literal["done"]


class ErrorEvent(ResponseModel):
    """The run failed; no more events follow.

    ``resets_at`` is the epoch second a used-up usage window resets, when
    the provider said so; only a ``quota`` error carries one.
    """

    type: Literal["error"]
    code: ErrorCode
    message: str
    resets_at: int | None = Field(default=None, exclude_if=lambda value: value is None)
    error_detail: RunErrorDetail | None = None


class VaultFillEvent(BaseModel):
    """A saved password was filled into a field; the trail records the
    length, never the value."""

    type: Literal["vault_fill"]
    ref: str
    kind: str
    host: str
    field_role: str
    length: int


class ToolStepCountsEvent(BaseModel):
    """How much a step touched, where the call itself said so."""

    results: int | None = Field(default=None, exclude_if=lambda value: value is None)
    files: int | None = Field(default=None, exclude_if=lambda value: value is None)
    tabs: int | None = Field(default=None, exclude_if=lambda value: value is None)
    items: int | None = Field(default=None, exclude_if=lambda value: value is None)


class ToolStepEventOut(BaseModel):
    """One tool call a run made, as an account plus technical details.

    ``target`` names a site's host, an app or a file, never content: no
    typed value, query or page text rides in a step. ``kind``,
    ``outcome`` and ``reason`` are closed sets the apps read openly, so
    a newer engine's value decodes as unknown there; an older app skips
    the whole event type, which is how this member joins the union
    without an API version bump.
    """

    type: Literal["tool_step"]
    call_id: str
    agent: int
    depth: int
    kind: ToolStepKind
    tool: str
    target: str | None
    outcome: ToolStepOutcome
    reason: ToolStepReason | None
    counts: ToolStepCountsEvent
    started_at: str
    duration_ms: int | None


class SecretRequestedEvent(BaseModel):
    """The private card asking the owner for a secret. Copy only:
    the value the owner types is never in an event."""

    type: Literal["secret_requested"]
    request_id: str
    label: str
    reason: str
    site: str
    kind: SecretKind


class SecretResolvedEvent(ResponseModel):
    type: Literal["secret_resolved"]
    request_id: str
    status: SecretResolution
    #: The opaque vault entry ref once saved; null otherwise.
    entry_ref: str | None = None


class HelpRequestedEvent(BaseModel):
    """The run paused at a step only the owner may pass (task 249).
    The kind only: no page text rides in this event."""

    type: Literal["help_requested"]
    request_id: str
    kind: HelpKind


class HelpResolvedEvent(BaseModel):
    type: Literal["help_resolved"]
    request_id: str
    status: HelpStatus


class StartedEvent(BaseModel):
    type: Literal["started"]


RunEventOut = Annotated[
    TextDeltaEvent
    | ToolCallEvent
    | UsageEvent
    | DoneEvent
    | ErrorEvent
    | ApprovalRequestedEvent
    | ApprovalResolvedEvent
    | VaultFillEvent
    | ToolStepEventOut
    | StepRefusedEvent
    | SecretRequestedEvent
    | SecretResolvedEvent
    | HelpRequestedEvent
    | HelpResolvedEvent
    | StartedEvent,
    Field(discriminator="type"),
]
"""One run event payload, discriminated on ``type``."""

_RUN_EVENT_ADAPTER: TypeAdapter[RunEventOut] = TypeAdapter(RunEventOut)


def run_event_from_json(data: JsonObject) -> RunEventOut:
    """Parse a persisted event payload into its typed response model.

    Raises ``ValidationError`` when the stored payload does not match the
    published event schema.
    """
    if data.get("type") == "approval_requested" and "categories" not in data:
        # Stored before the category set existed: adapt on read to the
        # one category the event carries, never rewriting the log.
        category = data.get("category")
        if isinstance(category, str):
            data = {**data, "categories": [category]}
    event = _RUN_EVENT_ADAPTER.validate_python(data)
    if isinstance(event, ErrorEvent):
        detail = error_detail(event.code, event.message, event.resets_at)
        if detail is not None:
            event.error_detail = detail
    return event
