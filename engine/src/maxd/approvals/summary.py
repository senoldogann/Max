"""A bounded description of the resolved target, not a model-written reason."""

import json
import unicodedata
from urllib.parse import urlsplit

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.types import ApprovalCategory
from maxd.json_types import JsonObject


def _label(text: str | None, limit: int) -> str:
    if text is None:
        return ""
    # Remove control and formatting characters, including direction overrides.
    flat = "".join(char for char in text if unicodedata.category(char)[0] != "C" or char.isspace())
    return " ".join(flat.split())[:limit]


def _punycode_host(url: str) -> str:
    try:
        host = urlsplit(url).hostname
        return _label(host.encode("idna").decode("ascii").lower(), 254) if host else ""
    except (ValueError, UnicodeError):
        return ""


def target_details(target: ToolTarget) -> JsonObject:
    return {
        "host": _punycode_host(target.url),
        "bundle_id": _label(target.app_bundle_id, 160),
        "action": _label(target.action, 32),
        "role": _label(target.role, 32),
        "name": _label(target.name, 100),
        "key": _label(target.key, 40),
        # Do not put typed passwords, card details, or private text in API/event logs.
        "text_length": len(target.text) if target.text is not None else None,
    }


def approval_summary(category: ApprovalCategory, details: JsonObject) -> str:
    def quoted(field: str) -> str:
        value = details[field]
        return json.dumps(value, ensure_ascii=False) if isinstance(value, str) and value else ""

    title = {
        "payment": "Payment",
        "send": "Send",
        "delete": "Delete",
        "system_settings": "System settings",
    }[category]
    parts = [f"{title}: {quoted('action')}"]
    for field in ("host", "bundle_id", "role", "name", "key"):
        if value := quoted(field):
            parts.append(f"{field.replace('_', ' ')} {value}")
    if isinstance(length := details["text_length"], int):
        parts.append(f"typed text ({length} characters; contents hidden)")
    return ", ".join(parts)
