"""The bodies of the message routes, with the ``reply_to`` a sent message may carry.

Split out of ``routes.py`` with ``reply_to`` (docs/rich-replies.md, task 641).
"""

from typing import Self
from uuid import UUID

from pydantic import UUID4, BaseModel, ConfigDict, Field, field_validator, model_validator

from maxd.agent.instant.admission import MessageSource
from maxd.attachments.limits import MAX_PER_MESSAGE
from maxd.reply_to import ReplyTarget
from maxd.turn_location import TurnLocation

# One message is at most this many characters; over it the route answers 422.
MAX_MESSAGE_TEXT_LENGTH = 100_000


class ReplyToBody(BaseModel):
    """The message, and optionally the one item and choice in it, a message replies to.

    ``option_id`` is the chosen option of a question, or the card's 1-based
    place in a card list (needed unless the list holds one card); it names
    nothing without ``item_id``. Unknown fields are refused, so a typo is a
    422 instead of a reply sent without its target.
    """

    model_config = ConfigDict(extra="forbid")

    message_id: str = Field(min_length=1, max_length=64)
    item_id: str | None = Field(default=None, min_length=1, max_length=128)
    option_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]?$")

    @field_validator("message_id")
    @classmethod
    def _stored_form(cls, value: str) -> str:
        # Message ids are stored as bare hex; a dashed UUID names the same row.
        try:
            return UUID(value).hex
        except ValueError:
            return value

    @model_validator(mode="after")
    def _option_needs_item(self) -> Self:
        if self.option_id is not None and self.item_id is None:
            raise ValueError("option_id needs item_id.")
        return self

    def target(self) -> ReplyTarget:
        return ReplyTarget(self.message_id, self.item_id, self.option_id)


def reply_target(body: ReplyToBody | None) -> ReplyTarget | None:
    return body.target() if body is not None else None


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
    #: What this message replies to (task 641); a reply keeps its target when
    #: it also carries a location.
    reply_to: ReplyToBody | None = None


class PutMessageBody(MessageText):
    """Body of the idempotent message PUT: the text and what it replies to.

    A retry compares ``reply_to`` as well as ``text``: the same message id
    with a different target is a conflict (task 641).
    """

    reply_to: ReplyToBody | None = None
    #: Where the message came from (task 691); absent claims nothing.
    source: MessageSource | None = None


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
    #: The message, or the one card or option in it, this message replies to
    #: (task 641). Omitted by an app that sends no reply.
    reply_to: ReplyToBody | None = None
    #: Where the message came from (task 691); absent claims nothing.
    source: MessageSource | None = None

    @model_validator(mode="after")
    def _has_content(self) -> Self:
        if not self.text.strip() and not self.attachment_ids:
            raise ValueError("Send text or an attachment.")
        if len(set(self.attachment_ids)) != len(self.attachment_ids):
            raise ValueError("An attachment is listed twice.")
        return self
