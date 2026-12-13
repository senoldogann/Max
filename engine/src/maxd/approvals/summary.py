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


def target_details(target: ToolTarget) -> JsonObject:
    """The stored target of an approval. A file change keeps its whole review
    here, in the approval record only: the summary and the API read the card."""
    details: JsonObject = {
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
    }
    if target.file_review is not None:
        details["file_review"] = {
            "kind": target.file_review.kind,
            "body": target.file_review.body,
        }
    return details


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
        "run_commands": "Run commands",
    }[category]
    parts = [f"{title}: {quoted('action')}"]
    for field in ("host", "bundle_id", "role", "name", "key"):
        if value := quoted(field):
            parts.append(f"{field.replace('_', ' ')} {value}")
    if isinstance(length := details["text_length"], int):
        parts.append(f"typed text ({length} characters; contents hidden)")
    return ", ".join(parts)
