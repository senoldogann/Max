"""Unit tests: which provider can take which kind, refused by name, no fallback."""

from maxd.attachments.support import attachment_rejection


def test_claude_subscription_takes_every_kind() -> None:
    assert attachment_rejection("claude-subscription", ["image", "pdf", "text", "video"]) is None
    assert attachment_rejection("scripted", ["image", "pdf", "text", "video"]) is None


def test_opencode_go_takes_a_video_because_it_only_ever_gets_the_stub() -> None:
    """Task 574: no provider receives video bytes, so none refuses a video."""
    assert attachment_rejection("opencode-go", ["video"]) is None
    assert attachment_rejection("opencode-go", ["text", "video"]) is None


def test_opencode_go_takes_text_files_and_refuses_the_rest_by_name() -> None:
    assert attachment_rejection("opencode-go", ["text"]) is None
    image = attachment_rejection("opencode-go", ["text", "image"])
    assert image is not None and "opencode-go" in image and "photo" in image
    pdf = attachment_rejection("opencode-go", ["pdf"])
    assert pdf is not None and "opencode-go" in pdf and "PDF" in pdf
