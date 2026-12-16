"""Typed JSON messages of the live-view WebSocket (``/v1/live``, task 391).

FastAPI leaves a WebSocket out of ``openapi.json``, so these models are
the live socket's wire contract instead: ``scripts/generate_live_schema.py``
exports them to the committed ``engine/live-schema.json`` beside
``openapi.json``, a test fails when that file drifts from the models,
and the contract gate compares it against the newest ``stable-*``
tag's copy with the same classes it applies to ``openapi.json``
(``tests/support/api_compat.py``). The route parses client messages
through these models and sends server messages built from them, so
the exported schema cannot describe a shape the engine does not use.
The binary frames between the JSON messages are not covered here;
their header is ``maxd.live.frames``.

Extra keys: the parser ignores them on the token, watch, stop and
key-frame messages, so those models allow them; the desktop ack, the
control hand-over and the owner input must carry exactly their own
keys, so those models forbid extras.
"""

from typing import Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator
from pydantic.json_schema import models_json_schema

from maxd.json_types import JsonObject
from maxd.live.handoff import Holder
from maxd.live.remote_input import InputEvent

#: One run id, as the engine mints them; a client may pick the page to watch.
#: Anchored: a JSON Schema ``pattern`` is a search, not a full match.
RUN_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class LiveTokenMessage(BaseModel):
    """The first client message: the device token, before any control."""

    model_config = ConfigDict(extra="allow")

    token: str


class LiveWatchMessage(BaseModel):
    """Watch one stream at most this large; ``run_id`` picks the run's page."""

    model_config = ConfigDict(extra="allow")

    watch: Literal["browser", "desktop"]
    max_width: StrictInt = Field(default=1280, ge=1)
    max_height: StrictInt = Field(default=800, ge=1)
    run_id: str | None = Field(default=None, pattern=RUN_ID_PATTERN)


class LivePresenceMessage(BaseModel):
    """The client is in the foreground, or has left it (task 884).

    Sent on the live socket when the app comes to the foreground or
    leaves it, and repeated while it stays in the foreground; the
    engine expires a foreground report after 90 seconds, so a client
    that never sends one keeps today's push behaviour.
    """

    model_config = ConfigDict(extra="forbid")

    presence: Literal["foreground", "background"]


class LiveStopMessage(BaseModel):
    """Stop watching; the socket stays open for another watch."""

    model_config = ConfigDict(extra="allow")

    stop: Literal[True]


class LiveKeyFrameMessage(BaseModel):
    """Ask for a fresh desktop key frame after a gap or a decode error."""

    model_config = ConfigDict(extra="allow")

    request_key_frame: Literal[True]


class LiveDesktopAckMessage(BaseModel):
    """Cumulative flow-control ack: the newest desktop frame decoded.

    The sequence is the app's ``UInt64`` frame sequence; whether it
    names a frame the host sent is the desktop window's check, not
    the message shape's.
    """

    model_config = ConfigDict(extra="forbid")

    desktop_ack: StrictInt = Field(ge=0, le=2**64 - 1)


class LiveHandOverMessage(BaseModel):
    """Hand control of one run to the owner, or back to the agent.

    ``finish_step`` marks a take-over where the owner finishes the
    current step themselves in the live view; it only rides on a
    hand-over to the owner.
    """

    model_config = ConfigDict(extra="forbid")

    control: Holder
    run_id: str = Field(pattern=RUN_ID_PATTERN)
    finish_step: StrictBool = False

    @model_validator(mode="after")
    def _finish_step_only_for_owner(self) -> Self:
        if self.finish_step and self.control is not Holder.OWNER:
            raise ValueError("finish_step only on a hand-over to the owner")
        return self


class LiveInputMessage(BaseModel):
    """One batch of the owner's pointer, wheel and key events for a
    held run's page, in the order they happened.

    The events are ``maxd.live.remote_input``'s, the same models the
    batch is dispatched through, so the schema names every event
    shape the socket accepts.
    """

    model_config = ConfigDict(extra="forbid")

    # The length bounds are InputBatch's own (remote_input._BATCH_EVENTS).
    input: list[InputEvent] = Field(min_length=1, max_length=64)
    run_id: str = Field(pattern=RUN_ID_PATTERN)


class LiveBrowserIdleMessage(BaseModel):
    """The browser has no page to show, or has one again."""

    browser_idle: bool


class LiveHandOverReplyMessage(BaseModel):
    """Who holds control of the run after a hand-over message."""

    control: Holder
    run_id: str


class LiveErrorMessage(BaseModel):
    """A refused message or an unavailable stream; ``code`` when one is named."""

    code: str | None = Field(default=None, exclude_if=lambda code: code is None)
    error: str


class LiveVersionMismatchMessage(BaseModel):
    """The API-version refusal, sent before the socket closes with 4426."""

    code: str
    error: str
    api_version: int


#: Every message the app may send, in the order the schema lists them.
CLIENT_MESSAGES: tuple[type[BaseModel], ...] = (
    LiveTokenMessage,
    LivePresenceMessage,
    LiveWatchMessage,
    LiveStopMessage,
    LiveKeyFrameMessage,
    LiveDesktopAckMessage,
    LiveHandOverMessage,
    LiveInputMessage,
)

#: Every JSON message the engine may send; frames travel as binary.
SERVER_MESSAGES: tuple[type[BaseModel], ...] = (
    LiveBrowserIdleMessage,
    LiveHandOverReplyMessage,
    LiveErrorMessage,
    LiveVersionMismatchMessage,
)

LiveServerMessage = (
    LiveBrowserIdleMessage
    | LiveHandOverReplyMessage
    | LiveErrorMessage
    | LiveVersionMismatchMessage
)


def live_schema() -> JsonObject:
    """The exported live-socket schema, as committed in ``live-schema.json``.

    Client messages are the request direction and server messages the
    response direction for the contract gate; shared nested schemas
    (the ``Holder`` enum, the input events) sit under
    ``components.schemas`` so the gate resolves ``$ref`` exactly as
    it does for ``openapi.json``.
    The generator stamps ``info.x-max-api-version`` the way
    ``generate_openapi.py`` stamps ``openapi.json``.
    """
    models = [*CLIENT_MESSAGES, *SERVER_MESSAGES]
    _definitions, schema = models_json_schema(
        [(model, "validation") for model in models],
        ref_template="#/components/schemas/{model}",
    )
    definitions = cast(JsonObject, schema["$defs"])
    client_names = {model.__name__ for model in CLIENT_MESSAGES}
    server_names = {model.__name__ for model in SERVER_MESSAGES}
    return {
        "info": {"title": "Max live-view socket (/v1/live)"},
        "client_messages": {
            model.__name__: definitions[model.__name__] for model in CLIENT_MESSAGES
        },
        "server_messages": {
            model.__name__: definitions[model.__name__] for model in SERVER_MESSAGES
        },
        "components": {
            "schemas": {
                name: definition
                for name, definition in definitions.items()
                if name not in client_names | server_names
            }
        },
    }
