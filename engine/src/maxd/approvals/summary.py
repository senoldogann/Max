"""A bounded description of the resolved target, not a model-written reason."""

import json
import unicodedata
from urllib.parse import urlsplit

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.types import ApprovalCategory
from maxd.json_types import JsonObject


def clean_label(text: str | None, limit: int) -> str:
    if text is None:
        return ""
    # Remove control and formatting characters, including direction overrides.
    flat = "".join(char for char in text if unicodedata.category(char)[0] != "C" or char.isspace())
    return " ".join(flat.split())[:limit]


def punycode_host(url: str) -> str:
    try:
        host = urlsplit(url).hostname
        return clean_label(host.encode("idna").decode("ascii").lower(), 254) if host else ""
    except (ValueError, UnicodeError):
        return ""


#: Ports a scheme implies, so an origin only spells a port that differs.
_DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443, "ftp": 21}


def site_origin(url: str) -> str:
    """``url`` as an origin: scheme, punycode host, and a non-default port.

    The upload card's Site row (task 327): ``http://site:8080`` and
    ``https://site`` must not read as the same site. A ``file:`` frame's
    origin is ``file://`` as the browser reports it. Anything that is not
    an origin Max can spell comes back empty, never as a bare host.
    """
    try:
        split = urlsplit(url)
        port = split.port
    except ValueError:
        return ""
    scheme = split.scheme.lower()
    if scheme == "file":
        return "file://"
    host = punycode_host(url)
    if scheme not in _DEFAULT_PORTS or not host:
        return ""
    if ":" in host:
        host = f"[{host}]"
    if port is None or port == _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def target_details(target: ToolTarget) -> JsonObject:
    return {
        "host": punycode_host(target.url),
        "bundle_id": clean_label(target.app_bundle_id, 160),
        "action": clean_label(target.action, 32),
        "role": clean_label(target.role, 32),
        "name": clean_label(target.name, 100),
        "key": clean_label(target.key, 40),
        # Do not put typed passwords, card details, or private text in API/event logs.
        "text_length": len(target.text) if target.text is not None else None,
        # Form field names only, never their values.
        "fields": [
            clean_label(field, 80) for field in target.fields[:20] if clean_label(field, 80)
        ],
        # A shell command is what the owner approves, so it is stored
        # bounded like the card's first row; the card shows it whole.
        "command": clean_label(target.command, 280),
        "cwd": clean_label(target.cwd, 160),
    }


def approval_summary(category: ApprovalCategory, details: JsonObject) -> str:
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
    }[category]
    parts = [f"{title}: {quoted('action')}"]
    if command := quoted("command"):
        parts.append(f"command {command}")
    for field in ("host", "bundle_id", "role", "name", "key"):
        if value := quoted(field):
            parts.append(f"{field.replace('_', ' ')} {value}")
    if isinstance(length := details["text_length"], int):
        parts.append(f"typed text ({length} characters; contents hidden)")
    return ", ".join(parts)
