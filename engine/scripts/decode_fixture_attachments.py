"""The composer-attachment captures (task 574).

The three routes carry a file, not JSON: the upload is raw bytes
under the conversation and filename headers, the read answers the
stored bytes, and the delete answers 204. ``Capture.call`` speaks
JSON, so these go through urllib directly and record the status
only, as every void route's fixture does. The routes and the
``attachments`` feature are already in the baseline tag
(docs/architecture/guarded-routes.md), so the capture is live on
both engines and never synthesised.
"""

import urllib.error
import urllib.request
import uuid
from typing import TYPE_CHECKING

from decode_fixture_table import ROUTES
from upgrade_client import ApiError, Client

if TYPE_CHECKING:
    from decode_fixture_routes import Capture

#: One small text file: a kind the engine stores unchanged, so the
#: read must answer exactly these bytes.
_FIXTURE_BYTES = b"Fixture attachment.\n"
_FIXTURE_NAME = "fixture.txt"


def _raw(
    client: Client, method: str, path: str, body: bytes | None, headers: dict[str, str]
) -> tuple[int, bytes]:
    """One raw request; an HTTP error raises ApiError, as http_status_json."""
    request = urllib.request.Request(client.base_url + path, data=body, method=method)
    for name, value in (client.headers(client.token) | headers).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        raise ApiError(f"{method} {path} -> {error.code}: {detail}", status=error.code) from error


def _record(capture: "Capture", name: str, status: int, expected: int) -> None:
    if status != expected:
        raise ApiError(f"{name} answered {status}, expected {expected}", status=status)
    route = next(item for item in ROUTES if item.name == name)
    capture.record(route, status, {"status": status})


def capture_attachments(client: Client, capture: "Capture", conversation_id: str) -> None:
    """Upload one throwaway file, read it back, then delete it."""
    path = f"/v1/attachments/{uuid.uuid4()}"
    status, _ = _raw(
        client,
        "PUT",
        path,
        _FIXTURE_BYTES,
        {
            "X-Max-Conversation-Id": conversation_id,
            # The header carries the name percent-encoded; a plain
            # ASCII name is its own encoding.
            "X-Max-Filename": _FIXTURE_NAME,
            "Content-Type": "text/plain",
        },
    )
    _record(capture, "attachment-upload", status, 201)
    status, body = _raw(client, "GET", path, None, {})
    if body != _FIXTURE_BYTES:
        raise ApiError(f"attachment-read answered {len(body)} bytes, not the uploaded file")
    _record(capture, "attachment-read", status, 200)
    status, _ = _raw(client, "DELETE", path, None, {})
    _record(capture, "attachment-delete", status, 204)
