"""The block a running run reads when the owner steers it mid-run (task 340).

An owner message sent while a chat run is working is delivered at the
run's next tool boundary, as one extra text block after the tool result.
The block says where the words came from and fences each message, so the
model reads them as the owner's steering for the reply it is already
writing, never as tool output. The fence is a delimiter, not a trust
boundary: the words are the owner's own, so only a literal fence tag in
them is escaped, to keep one message from closing its own fence early.
"""

import re
from collections.abc import Sequence

#: The one line before the fences: provenance and what to do with it.
STEERING_INSTRUCTION = (
    "The owner sent the following message(s) while you were working; "
    "they steer this reply, so follow them over your earlier plan."
)

_FENCE_TAG = re.compile(r"<(/?owner_message)", re.IGNORECASE)


def _escape_fence(text: str) -> str:
    """``text`` with any fence tag in it escaped, so it stays inside its fence."""
    return _FENCE_TAG.sub(r"<\\\1", text)


def owner_steering_block(texts: Sequence[str]) -> str:
    """The extra tool-result block carrying steered owner messages, in order."""
    fenced = "\n".join(
        f"<owner_message>\n{_escape_fence(text)}\n</owner_message>" for text in texts
    )
    return f"{STEERING_INSTRUCTION}\n{fenced}"
