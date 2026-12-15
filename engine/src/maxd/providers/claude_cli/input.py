"""The CLI's stdin: one plain prompt, or one stream-json message that holds files.

Without attachments the prompt is the transcript the CLI always got. With
attachments, stdin carries one JSON ``user`` message whose content blocks are
the files themselves: an image as a base64 image block, a PDF as a base64
document block, a text file as fenced text (docs/composer-attachments.md,
"Model input"). A video is the exception: Max cannot watch videos, so it is
a fenced stub and its bytes are never a block (task 574). Each file sits
inside a nonce fence, so its content can neither close the fence nor pass
for instructions, and the transcript follows the files as the last text block.
"""

import base64
import json
from collections.abc import Sequence
from dataclasses import dataclass

from maxd.attachments.records import PromptAttachment
from maxd.attachments.render import (
    EARLIER,
    LATEST,
    Turn,
    fence_close,
    fence_open,
    stub_section,
    text_section,
)
from maxd.json_types import JsonObject, JsonValue
from maxd.providers.base import ChatMessage
from maxd.providers.claude_cli.parse import build_prompt


@dataclass(frozen=True, slots=True)
class CliInput:
    """What goes on the CLI's stdin, and whether it is one stream-json line."""

    stdin: str
    stream_json: bool


def _text_block(text: str) -> JsonObject:
    return {"type": "text", "text": text}


def _native_block(attachment: PromptAttachment) -> JsonObject:
    """An image or a PDF as the CLI's own content block."""
    data = base64.b64encode(attachment.data or b"").decode("ascii")
    kind = "image" if attachment.kind == "image" else "document"
    return {
        "type": kind,
        "source": {"type": "base64", "media_type": attachment.media_type, "data": data},
    }


def _filed(
    messages: Sequence[ChatMessage],
) -> list[tuple[PromptAttachment, Turn]]:
    """Every attachment in the history, oldest first, with the turn it came from."""
    latest = len(messages) - 1
    return [
        (attachment, LATEST if position == latest else EARLIER)
        for position, message in enumerate(messages)
        for attachment in message.attachments
    ]


def build_input(messages: Sequence[ChatMessage], nonce: str) -> CliInput:
    """The CLI's stdin for one run; ``nonce`` fences every file it carries.

    Raises ``ValueError`` when the conversation does not end with a user
    message, as the plain prompt does.
    """
    transcript = build_prompt(messages)
    files = _filed(messages)
    if not files:
        return CliInput(transcript, False)
    content: list[JsonValue] = []
    for index, (attachment, turn) in enumerate(files, start=1):
        content.append(_text_block(fence_open(attachment, index, len(files), turn, nonce)))
        if attachment.kind == "video" or attachment.data is None:
            content.append(_text_block(stub_section(attachment, turn)))
        elif attachment.kind == "text":
            body = attachment.data.decode("utf-8-sig")
            content.append(_text_block(text_section(body, nonce)))
        else:
            content.append(_native_block(attachment))
        content.append(_text_block(fence_close(index, nonce)))
    if transcript.strip():
        content.append(_text_block(transcript))
    message: JsonObject = {"role": "user", "content": content}
    line = json.dumps({"type": "user", "message": message}, ensure_ascii=False)
    return CliInput(f"{line}\n", True)
