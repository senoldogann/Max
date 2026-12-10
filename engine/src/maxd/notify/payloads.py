"""APNs payloads for the three pushes Max sends; pure, so no key or network."""

import json

from maxd.json_types import JsonObject

#: Apple rejects a payload larger than this many bytes.
MAX_PAYLOAD_BYTES = 4096
BODY_LIMIT = 160
TITLE_LIMIT = 64

#: The category the apps register for the Allow and Deny actions.
APPROVAL_CATEGORY = "APPROVAL"
APPROVAL_TITLE = "Max is waiting for you"
BLOCKED_TITLE = "Max is blocked"


def cut_on_word(text: str, limit: int) -> str:
    """Collapse whitespace, then cut on a word boundary inside ``limit``.

    A single word longer than the limit has no boundary to cut on and ends
    with the ellipsis at the limit.
    """
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    head = flat[: limit - 1]
    if flat[limit - 1] != " " and " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip() + "…"


def _alert(title: str, body: str, category: str | None) -> JsonObject:
    aps: JsonObject = {
        "alert": {
            "title": cut_on_word(title, TITLE_LIMIT),
            "body": cut_on_word(body, BODY_LIMIT),
        },
        "sound": "default",
    }
    if category is not None:
        aps["category"] = category
    return {"aps": aps}


def approval_payload(approval_id: str, summary: str) -> JsonObject:
    """An actionable push: the app shows Allow and Deny for this approval."""
    payload = _alert(APPROVAL_TITLE, summary, APPROVAL_CATEGORY)
    payload["approval_id"] = approval_id
    return payload


def finished_payload(run_id: str, conversation_id: str, title: str, summary: str) -> JsonObject:
    """A scheduled run finished; the row opens its chat."""
    payload = _alert(title, summary, None)
    payload["run_id"] = run_id
    payload["conversation_id"] = conversation_id
    return payload


def blocked_payload(run_id: str, message: str) -> JsonObject:
    """The provider's usage window is used up, so the run could not start."""
    payload = _alert(BLOCKED_TITLE, message, None)
    payload["run_id"] = run_id
    return payload


def payload_size(payload: JsonObject) -> int:
    """The payload's size in UTF-8 bytes, as Apple counts it."""
    return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def fits(payload: JsonObject) -> bool:
    """True when the payload is inside Apple's size limit."""
    return payload_size(payload) <= MAX_PAYLOAD_BYTES
