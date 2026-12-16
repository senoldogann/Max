"""A bounded description of the resolved target, not a model-written reason."""

import json
import unicodedata
from urllib.parse import urlsplit

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.types import ApprovalCategory
from maxd.json_types import JsonObject
from maxd.net.addresses import browser_host

#: Default-ignorable code points that are not in a ``C*`` category, so
#: ``visible_command`` would otherwise show them raw and invisible: the
#: combining grapheme joiner, the Khmer and Mongolian variation selectors,
#: the Hangul fillers, and the two variation-selector blocks. They carry
#: no ink but can hide bytes in a command or message a card must show whole
#: (review 528 r2, N2). The ``C*`` default-ignorables (soft hyphen, BOM,
#: bidi marks, tag characters U+E0000-E007F) are already escaped by the
#: ``C*`` branch below.
_DEFAULT_IGNORABLE = (
    (0x034F, 0x034F),  # COMBINING GRAPHEME JOINER
    (0x115F, 0x1160),  # HANGUL CHOSEONG FILLER..JUNGSEONG FILLER
    (0x17B4, 0x17B5),  # KHMER VOWEL INHERENT AQ..AA
    (0x180B, 0x180F),  # MONGOLIAN FREE VARIATION SELECTOR ONE..FOUR, VOWEL SEPARATOR
    (0x3164, 0x3164),  # HANGUL FILLER
    (0xFE00, 0xFE0F),  # VARIATION SELECTOR-1..16
    (0xFFA0, 0xFFA0),  # HALFWIDTH HANGUL FILLER
    (0xE0100, 0xE01EF),  # VARIATION SELECTOR SUPPLEMENT
    # Blank glyphs that are not default-ignorable but carry no ink either:
    # paired with a space they are a binary alphabet a card cannot show
    # (review 528 r2, N2 hardening).
    (0x2800, 0x2800),  # BRAILLE PATTERN BLANK
    (0xFFFC, 0xFFFC),  # OBJECT REPLACEMENT CHARACTER
    (0x13441, 0x13442),  # EGYPTIAN HIEROGLYPH FULL/HALF BLANK
    (0x1D159, 0x1D159),  # MUSICAL SYMBOL NULL NOTEHEAD
)


def _is_default_ignorable(char: str) -> bool:
    code = ord(char)
    return any(start <= code <= end for start, end in _DEFAULT_IGNORABLE)


def clean_label(text: str | None, limit: int) -> str:
    if text is None:
        return ""
    # Remove control and formatting characters, including direction overrides.
    flat = "".join(
        char
        for char in text
        if (unicodedata.category(char)[0] != "C" or char.isspace())
        and not _is_default_ignorable(char)
    )
    return " ".join(flat.split())[:limit]


def visible_command(command: str | None) -> str:
    """A shell command exactly as written, with invisible characters shown.

    The owner approves the command itself, so nothing collapses or is
    cut (review-424): newlines, tabs and carriage returns read as
    ``⏎``, ``⇥`` and ``␍``, every other whitespace character (a
    no-break or ideographic space, U+2028/U+2029 included) as a
    ``\\uNNNN`` escape, so only U+0020 reads as a plain space
    (review-424-r2), other control and formatting characters
    (direction overrides included) as ``\\xNN`` / ``\\uNNNN`` escapes,
    every default-ignorable code point (variation selectors, Hangul
    fillers, and the other non-``C`` Default_Ignorable_Code_Point
    ranges) the same way (review 528 r2, N2), and every other
    character, repeated spaces included, stays.

    Emoji joiners and selectors read as escapes, the way the zero-width
    joiner already does today: ``👩‍💻`` shows the U+200D and ``❤️``
    shows the U+FE0F, so a variation selector hidden in a message is
    spelled out instead of riding the card invisibly (review 528 r2,
    N2's "escape them, and note it").
    """
    if not command:
        return ""
    shown: list[str] = []
    for char in command:
        if char == "\n":
            shown.append("⏎")
        elif char == "\t":
            shown.append("⇥")
        elif char == "\r":
            shown.append("␍")
        elif char != " " and (char.isspace() or char in ("\u2028", "\u2029")):
            shown.append(f"\\u{ord(char):04x}")
        elif unicodedata.category(char)[0] == "C" or _is_default_ignorable(char):
            code = ord(char)
            shown.append(f"\\x{code:02x}" if code <= 0xFF else f"\\u{code:04x}")
        else:
            shown.append(char)
    return "".join(shown)


def display_host(url: str) -> str:
    """The URL's host as the browser opens it: always the ASCII (punycode) form.

    A card never decodes ``xn--``: a lookalike such as ``xn--pple-43d.com``
    would read as ``\u0430pple.com``, so the card would give the owner less
    protection than the browser's address bar.
    """
    try:
        host = urlsplit(url).hostname
        return clean_label(browser_host(host), 254) if host else ""
    except (ValueError, UnicodeError):
        return ""


#: Ports a scheme implies, so an origin only spells a port that differs.
_DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443, "ftp": 21}


def site_origin(url: str) -> str:
    """``url`` as an origin: scheme, browser-folded host, and a non-default port.

    The upload rule compares origins (task 327, 398): ``http://site:8080`` and
    ``https://site`` must not read as the same site, and a browser-folded
    spelling of the same site must. A ``file:`` frame's origin is ``file://``
    as the browser reports it. Anything that is not an origin Max can spell
    comes back empty, never as a bare host.
    """
    try:
        split = urlsplit(url)
        port = split.port
    except ValueError:
        return ""
    scheme = split.scheme.lower()
    if scheme == "file":
        return "file://"
    try:
        host = browser_host(split.hostname or "")
    except (UnicodeError, ValueError):
        return ""
    if scheme not in _DEFAULT_PORTS or not host:
        return ""
    if ":" in host:
        host = f"[{host}]"
    if port is None or port == _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def display_origin(url: str) -> str:
    """``url`` as an origin with the host in the ASCII form a browser opens."""
    try:
        split = urlsplit(url)
        port = split.port
    except ValueError:
        return ""
    scheme = split.scheme.lower()
    if scheme == "file":
        return "file://"
    host = display_host(url)
    if scheme not in _DEFAULT_PORTS or not host:
        return ""
    if ":" in host:
        host = f"[{host}]"
    if port is None or port == _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def target_details(target: ToolTarget) -> JsonObject:
    """The stored target of an approval. A file change keeps its whole review
    here, in the approval record only: the summary and the API read the card."""
    details: JsonObject = {
        "host": display_host(target.url),
        "bundle_id": clean_label(target.app_bundle_id, 160),
        "action": clean_label(target.action, 32),
        "role": clean_label(target.role, 32),
        "name": clean_label(target.name, 100),
        "key": clean_label(target.key, 40),
        # A calendar write's resolved window and its calendar or list name.
        "when": clean_label(target.when, 80),
        "place": clean_label(target.place, 100),
        # Do not put typed passwords, card details, or private text in API/event logs.
        "text_length": len(target.text) if target.text is not None else None,
        # Form field names only, never their values.
        "fields": [
            clean_label(field, 80) for field in target.fields[:20] if clean_label(field, 80)
        ],
        # The saved login a fill fills (task 359): label, username and
        # field ref for the card, never the secret.
        "fill_entry_label": clean_label(target.fill_entry_label, 100),
        "fill_username": clean_label(target.fill_username, 100),
        "fill_field_ref": clean_label(target.fill_field_ref, 32),
        "fill_kind": clean_label(target.fill_kind, 32),
        # A card fill's payment facts (task 311): brand + last4, the
        # field-frame host and the amount as shown; never the number.
        "fill_card_brand": clean_label(target.fill_card_brand, 32),
        "fill_card_last4": clean_label(target.fill_card_last4, 4),
        "fill_frame_host": clean_label(target.fill_frame_host, 160),
        "fill_amount": clean_label(target.fill_amount, 80),
        # A shell command is what the owner approves, so the audit row
        # stores it whole and exactly as written (the tool caps its
        # length); the card and summary show it visibly (review-424).
        "command": target.command or "",
        "cwd": clean_label(target.cwd, 160),
    }
    if target.file_review is not None:
        details["file_review"] = {
            "kind": target.file_review.kind,
            "body": target.file_review.body,
        }
    return details


def approval_summary(category: ApprovalCategory, details: JsonObject) -> str:
    if details.get("action") == "fill_secret":
        # The fill card's own sentence (task 359): which saved login,
        # for which username, on which host. The secret never reaches
        # the target, so it cannot reach this sentence; the gate also
        # redacts the summary through the run's filled secrets.
        label = details.get("fill_entry_label")
        username = details.get("fill_username")
        host = details.get("host")
        fill_kind = details.get("fill_kind")
        what = {"address": "address", "personal_info": "personal info", "card": "card"}.get(
            fill_kind if isinstance(fill_kind, str) else "", "password"
        )
        if isinstance(label, str) and label:
            sentence = f"Fill the saved {what} for {label}"
            if isinstance(username, str) and username:
                sentence += f" ({username})"
            if isinstance(host, str) and host:
                sentence += f" on {host}"
            return sentence

    def quoted(field: str) -> str:
        value = details[field]
        return json.dumps(value, ensure_ascii=False) if isinstance(value, str) and value else ""

    title = {
        "web_browsing": "Web browsing",
        "desktop_control": "Mac control",
        "memory": "Memory",
        "payment": "Payment",
        "send": "Send",
        "delete": "Delete",
        "system_settings": "System settings",
        "run_commands": "Run commands",
    }[category]
    parts = [f"{title}: {quoted('action')}"]
    raw_command = details["command"]
    if isinstance(raw_command, str) and raw_command:
        # The full command, visibly: a summary that collapses a newline
        # into a space describes a different command (review-424).
        parts.append(f"command {json.dumps(visible_command(raw_command), ensure_ascii=False)}")
    for field in ("host", "bundle_id", "role", "name", "key", "when", "place"):
        if value := quoted(field):
            parts.append(f"{field.replace('_', ' ')} {value}")
    if isinstance(length := details["text_length"], int):
        parts.append(f"typed text ({length} characters; contents hidden)")
    return ", ".join(parts)
