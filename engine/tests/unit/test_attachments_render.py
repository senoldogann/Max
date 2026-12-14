"""Unit tests: a text-only provider's prompt never decodes an image or a PDF.

Review M1: OpenCode Go called ``decode`` on an earlier photo's bytes. Earlier
files are stubs now, and a newest-message image that reaches a text-only
provider is refused with a typed error instead of a decode crash.
"""

import pytest

from maxd.attachments.records import PromptAttachment
from maxd.attachments.render import EARLIER, LATEST, UnreadableAttachment, turn_with_files


def test_an_earlier_photo_is_a_stub_for_a_text_only_provider() -> None:
    photo = PromptAttachment("photo-id", "image", "photo.jpg", "image/jpeg", 4, None)
    rendered = turn_with_files("Look", (photo,), EARLIER, "n")
    assert "attachment id photo-id" in rendered and rendered.endswith("Look")


def test_a_newest_photo_with_its_bytes_is_refused_by_type() -> None:
    photo = PromptAttachment("photo-id", "image", "photo.jpg", "image/jpeg", 4, b"\xff\xd8\xff\xd9")
    with pytest.raises(UnreadableAttachment, match=r"photo\.jpg"):
        _ = turn_with_files("Look", (photo,), LATEST, "n")
