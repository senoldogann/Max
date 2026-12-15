"""Frame a desktop snapshot as untrusted text with the original fixed budget."""

import re
from secrets import token_hex

from maxd.desktop.view import Presentation

LOOK_MAX_CHARS = 8500
_BOUNDED_NOTE = "\n(View limited; more elements may exist.)"


def fenced_view(app: str, presentation: Presentation, truncated: bool) -> str:
    """The presentation as the model reads it: Max's marker line outside
    and above the untrusted fence, only screen-derived lines inside it.
    The whole string stays within :data:`LOOK_MAX_CHARS`: ``look`` and
    ``expand`` budget the presentation for the room this takes."""
    bounded: str = _BOUNDED_NOTE if truncated else ""
    body: str = presentation.text
    if presentation.marker:
        body = body.removeprefix(presentation.marker).removeprefix("\n")
    content = re.sub(r"</(?=untrusted-desktop)", r"<\\/", body, flags=re.IGNORECASE)
    nonce = token_hex(8)
    marker: str = f"{presentation.marker}\n" if presentation.marker else ""
    return (
        f"App: {app}\n{marker}"
        f'<untrusted-desktop nonce="{nonce}">\n'
        f'{content}{bounded}\n</untrusted-desktop nonce="{nonce}">'
    )


def presentation_budget(app: str) -> int:
    """Characters a presentation of ``app`` may carry so the fenced
    result, bounded note included, stays within the look cap."""
    nonce: str = "0" * 16
    frame: str = (
        f"App: {app}\n\n"
        f'<untrusted-desktop nonce="{nonce}">\n'
        f'{_BOUNDED_NOTE}\n</untrusted-desktop nonce="{nonce}">'
    )
    return LOOK_MAX_CHARS - len(frame)
