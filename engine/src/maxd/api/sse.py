"""Server-sent event formatting (pure functions)."""

import json

from maxd.json_types import JsonObject


def format_sse_event(event_id: int, event: JsonObject) -> str:
    """Format one persisted event as an SSE frame.

    The frame carries the monotonic event id, the event type and the event
    JSON, so a client can resume from ``Last-Event-ID``.
    """
    event_type = event.get("type", "")
    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    return f"id: {event_id}\nevent: {event_type}\ndata: {payload}\n\n"
