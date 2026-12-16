"""Frame the text the owner approved reading, without making it an instruction."""

import re
from secrets import token_hex

CLIPBOARD_FENCE_PREFIX = '<clipboard nonce="'


def fence_clipboard(text: str) -> str:
    nonce = token_hex(16)
    body = re.sub(r"</(?=clipboard)", r"<\\/", text, flags=re.IGNORECASE)
    return f'{CLIPBOARD_FENCE_PREFIX}{nonce}">\n{body}\n</clipboard nonce="{nonce}">'
