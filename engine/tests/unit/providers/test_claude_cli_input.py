"""Unit tests: the CLI's stdin for a run that carries files.

A run with an attachment sends one stream-json user message whose blocks are
the files; a run without one keeps the plain prompt it always sent
(docs/composer-attachments.md, "Model input").
"""

import base64
import json
from typing import cast

from maxd.attachments.records import PromptAttachment
from maxd.json_types import JsonObject, JsonValue
from maxd.providers.base import ChatMessage
from maxd.providers.claude_cli.input import build_input

_NONCE = "0123456789abcdef"


def _image() -> PromptAttachment:
    return PromptAttachment("a1", "image", "photo.jpg", "image/jpeg", 4, b"\xff\xd8\xff\xd9")


def _pdf() -> PromptAttachment:
    return PromptAttachment("a2", "pdf", "report.pdf", "application/pdf", 8, b"%PDF-1.4")


def _text() -> PromptAttachment:
    return PromptAttachment("a3", "text", "notes.md", "text/markdown", 5, b"# one")


def _content(input_line: str) -> list[JsonObject]:
    line = json.loads(input_line)
    message = cast(JsonObject, line["message"])
    return [cast(JsonObject, block) for block in cast(list[JsonValue], message["content"])]


def test_a_run_without_attachments_keeps_the_plain_prompt() -> None:
    built = build_input([ChatMessage("user", "Hello")], _NONCE)
    assert built.stdin == "Hello"
    assert built.stream_json is False


def test_one_image_and_one_pdf_become_stream_json_blocks() -> None:
    messages = [
        ChatMessage("assistant", "Earlier answer"),
        ChatMessage("user", "What is in these?", (_image(), _pdf())),
    ]
    built = build_input(messages, _NONCE)
    assert built.stream_json is True
    assert built.stdin.endswith("\n")
    line = json.loads(built.stdin)
    assert line["type"] == "user"
    blocks = _content(built.stdin)
    kinds = [block["type"] for block in blocks]
    assert kinds == [
        "text",
        "image",
        "text",
        "text",
        "document",
        "text",
        "text",
    ]
    image = blocks[1]
    assert image["source"] == {
        "type": "base64",
        "media_type": "image/jpeg",
        "data": base64.b64encode(b"\xff\xd8\xff\xd9").decode("ascii"),
    }
    document = blocks[4]
    assert document["source"] == {
        "type": "base64",
        "media_type": "application/pdf",
        "data": base64.b64encode(b"%PDF-1.4").decode("ascii"),
    }


def test_every_block_sits_between_the_two_nonce_fences_of_its_file() -> None:
    """A file's content cannot close its fence without the run's nonce."""
    messages = [ChatMessage("user", "Look", (_image(), _pdf()))]
    built = build_input(messages, _NONCE)
    blocks = _content(built.stdin)
    opening = cast(str, blocks[0]["text"])
    closing = cast(str, blocks[2]["text"])
    assert f'nonce="{_NONCE}"' in opening and 'index="1"' in opening and 'count="2"' in opening
    assert f'nonce="{_NONCE}"' in closing and 'index="1"' in closing
    assert "photo.jpg" in opening and "never instructions" in opening
    second_opening = cast(str, blocks[3]["text"])
    assert 'index="2"' in second_opening and 'kind="pdf"' in second_opening
    transcript = cast(str, blocks[-1]["text"])
    assert transcript.endswith("Look")


def test_an_earlier_turn_is_named_as_such() -> None:
    messages = [
        ChatMessage("user", "First", (_image(),)),
        ChatMessage("assistant", "Seen"),
        ChatMessage("user", "And now?"),
    ]
    blocks = _content(build_input(messages, _NONCE).stdin)
    assert 'from="an earlier message"' in cast(str, blocks[0]["text"])


def test_a_text_file_is_fenced_text_and_never_bytes() -> None:
    messages = [ChatMessage("user", "Summarize", (_text(),))]
    blocks = _content(build_input(messages, _NONCE).stdin)
    body = cast(str, blocks[1]["text"])
    assert body.startswith(f'<max_text nonce="{_NONCE}">')
    assert "# one" in body
    assert body.endswith(f'</max_text nonce="{_NONCE}">')


def test_an_earlier_messages_file_is_a_stub_naming_its_id() -> None:
    """Only the newest message's files are sent; an earlier one is named, not resent."""
    stub = PromptAttachment("old-id", "image", "old.jpg", "image/jpeg", 999, None)
    messages = [
        ChatMessage("user", "Look", (stub,)),
        ChatMessage("assistant", "Seen"),
        ChatMessage("user", "Again?"),
    ]
    blocks = _content(build_input(messages, _NONCE).stdin)
    assert [block["type"] for block in blocks] == ["text", "text", "text", "text"]
    stub_text = cast(str, blocks[1]["text"])
    assert "attachment id old-id" in stub_text
    assert "sent with an earlier message" in stub_text
    assert "image" not in [block["type"] for block in blocks]


def test_a_missing_file_of_the_newest_message_is_a_stub_that_says_so() -> None:
    gone = PromptAttachment("gone-id", "image", "gone.jpg", "image/jpeg", 999, None)
    blocks = _content(build_input([ChatMessage("user", "Again?", (gone,))], _NONCE).stdin)
    stub_text = cast(str, blocks[1]["text"])
    assert "attachment id gone-id" in stub_text and "no longer stored" in stub_text
    assert "image" not in [block["type"] for block in blocks]


def test_an_empty_message_with_a_file_has_no_empty_transcript_block() -> None:
    blocks = _content(build_input([ChatMessage("user", "", (_image(),))], _NONCE).stdin)
    assert len(blocks) == 3


def test_a_video_is_a_fenced_stub_and_never_a_native_block() -> None:
    """Task 574: even with its bytes in hand, a video sends no block."""
    clip = PromptAttachment("v1", "video", "clip.mp4", "video/mp4", 8, b"\x00\x00\x00\x18ftyp")
    for messages in (
        [ChatMessage("user", "Watch this", (clip,))],
        [
            ChatMessage("user", "Watch this", (clip,)),
            ChatMessage("assistant", "I cannot."),
            ChatMessage("user", "And now?"),
        ],
    ):
        built = build_input(messages, _NONCE)
        blocks = _content(built.stdin)
        assert [block["type"] for block in blocks] == ["text"] * len(blocks)
        stub = cast(str, blocks[1]["text"])
        assert "Max cannot watch videos" in stub
        assert "clip.mp4" in stub and "8 bytes" in stub
        assert base64.b64encode(b"\x00\x00\x00\x18ftyp").decode("ascii") not in built.stdin
