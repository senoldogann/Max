"""What each configured provider can take, refused before a run starts.

An attachment the provider cannot read fails the message call with a 422
that names the provider, so no run answers about a file it never saw
(docs/composer-attachments.md, "Model input"). There is no fallback: a
provider that cannot take the file is not asked.
"""

from collections.abc import Sequence

from maxd.attachments.records import AttachmentKind
from maxd.settings import ProviderName

#: Human words for the kinds a refusal names.
_KIND_WORDS: dict[AttachmentKind, str] = {
    "image": "photo",
    "pdf": "PDF",
    "text": "text file",
    "video": "video",
}


def attachment_rejection(provider: ProviderName, kinds: Sequence[AttachmentKind]) -> str | None:
    """The sentence refusing these kinds on ``provider``, or ``None`` when it takes them.

    The Claude CLI reads images and documents natively; OpenCode Go's chat
    shape holds text only, so an image or a PDF needs the other provider. A
    video is refused by neither: every provider gets the same fenced stub
    saying Max cannot watch it (task 574), so the message runs anywhere.
    """
    for kind in kinds:
        if _takes(provider, kind):
            continue
        return (
            f"{provider} cannot read a {_KIND_WORDS[kind]}. "
            "Switch Max to claude-subscription and try again."
        )
    return None


def _takes(provider: ProviderName, kind: AttachmentKind) -> bool:
    match provider:
        case "claude-subscription" | "scripted":
            return True
        case "opencode-go":
            return kind in ("text", "video")
