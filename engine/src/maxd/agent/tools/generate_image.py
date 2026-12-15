"""``generate_image``: a picture the model draws, attached to its reply (task 331).

Drawn mode only. The model writes the picture as SVG, or as HTML that draws
on a canvas; Max renders it to PNG in an isolated page (no network, no file
access; see :mod:`maxd.browser.drawing`), stores the PNG as an attachment of
the run's reply (see :mod:`maxd.store.drawn_images`), and shows the model
a copy at most 1568 px on its long side so it can check what it drew. Photo mode needs a paid image
API and is not built.

A drawing reads nothing from outside the model's own code, so the tool is
not a web read and is not gated: like a card, it is part of the answer.
"""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolImage, ToolRegistry, ToolResult, ToolSpec
from maxd.attachments.limits import (
    MAX_IMAGE_BYTES,
    MAX_IMAGE_EDGE,
    MAX_MESSAGE_BYTES,
    MAX_PER_MESSAGE,
)
from maxd.browser.drawing import Drawing, DrawingError, DrawingRenderer, Rendered
from maxd.browser.driver import BrowserConfig
from maxd.settings import Settings
from maxd.store.attachments import AttachmentCapacity, ConversationMissing
from maxd.store.drawn_images import DrawnBytesLimit, DrawnImageStore, DrawnLimit, DrawnPicture

#: The longest drawing code the tool takes.
MAX_CODE_CHARS = 200_000
#: The smallest edge of a picture, in pixels.
MIN_EDGE = 16


class Renderer(Protocol):
    """Turns a drawing into PNG bytes: :meth:`DrawingRenderer.render`."""

    async def render(self, drawing: Drawing) -> Rendered: ...


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["svg", "html"]
    code: str = Field(min_length=1, max_length=MAX_CODE_CHARS)
    width: int = Field(default=1024, ge=MIN_EDGE, le=MAX_IMAGE_EDGE)
    height: int = Field(default=1024, ge=MIN_EDGE, le=MAX_IMAGE_EDGE)


def _valid_arguments(arguments: JsonObject) -> bool:
    try:
        _Request.model_validate(arguments)
    except ValidationError:
        return False
    return True


class GenerateImage:
    """The ``generate_image`` tool: drawing code in, a PNG on the reply out."""

    def __init__(
        self, renderer: Renderer, store: DrawnImageStore, now: Callable[[], datetime]
    ) -> None:
        self._renderer = renderer
        self._store = store
        self._now = now

    @classmethod
    def on_this_mac(cls, settings: Settings) -> "GenerateImage":
        """The tool as the engine runs it: the engine's own browser channel, a fresh profile."""
        return cls(
            DrawingRenderer(BrowserConfig.from_settings(settings).channel),
            DrawnImageStore(settings.database_path, settings.attachments_dir),
            lambda: datetime.now(UTC),
        )

    def registry(self) -> ToolRegistry:
        spec = ToolSpec(
            "generate_image",
            "Draw a picture as SVG (kind 'svg') or an HTML page drawing on a canvas "
            "(kind 'html'); it becomes a PNG attached to your reply, and you see it. "
            "Nothing loads from the network or this Mac.",
            cast(JsonObject, _Request.model_json_schema()),
            _valid_arguments,
        )
        return ToolRegistry(((spec, self.draw),))

    async def draw(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = _Request.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "Give generate_image a kind (svg or html), the code, and a width and "
                f"height from {MIN_EDGE} to {MAX_IMAGE_EDGE}.",
                True,
            )
        drawing = Drawing(request.kind, request.code, request.width, request.height)
        try:
            rendered = await self._renderer.render(drawing)
        except DrawingError as error:
            return ToolResult(str(error), True)
        if len(rendered.png) > MAX_IMAGE_BYTES:
            return ToolResult("That picture is too large as a PNG. Draw it smaller.", True)
        if refusal := await self._save(
            run, DrawnPicture(rendered.png, drawing.width, drawing.height)
        ):
            return ToolResult(refusal, True)
        return ToolResult(
            f"Drew a {request.width} by {request.height} PNG; it is attached to your reply "
            "in full. A smaller copy follows so you can check it.",
            False,
            (ToolImage(rendered.preview, "image/jpeg"),),
        )

    async def _save(self, run: RunContext, picture: DrawnPicture) -> str | None:
        """Store the picture for the run's reply; the refusal text when it is not stored."""
        try:
            await asyncio.to_thread(
                self._store.save, run.run_id, run.conversation_id, picture, self._now()
            )
        except DrawnLimit:
            return f"A reply carries at most {MAX_PER_MESSAGE} pictures."
        except DrawnBytesLimit:
            return (
                f"A reply carries at most {MAX_MESSAGE_BYTES // (1024 * 1024)} MB of pictures, "
                "and this one would go past it, so it is not attached. Draw it smaller or simpler."
            )
        except (AttachmentCapacity, ConversationMissing):
            return "The picture could not be saved, so it is not attached."
        return None
