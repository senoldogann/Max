"""The composer-attachment captures (task 574).

The upload is raw bytes under the conversation and filename
headers and the delete answers 204. ``Capture.call`` speaks JSON,
so both go through urllib directly and record the status only, as
every void route's fixture does. The read is captured as the stored
file's bytes by ``decode_fixture_routes`` (task 623). The routes and the
``attachments`` feature are already in the baseline tag
(docs/architecture/guarded-routes.md), so the capture is live on
both engines and never synthesised. The thumbnail read (task 871)
is behind ``library_thumbnails``: an engine listing it answers the
uploaded picture's JPEG live, an older one synthesises the fixture.
"""

import urllib.error
import urllib.request
import uuid
from typing import TYPE_CHECKING

from decode_fixture_table import ROUTES
from upgrade_client import ApiError, Client
from upgrade_json import as_object

if TYPE_CHECKING:
    from decode_fixture_routes import Capture

#: One small text file: a kind the engine stores unchanged.
_FIXTURE_BYTES = b"Fixture attachment.\n"
_FIXTURE_NAME = "fixture.txt"
#: A real 1x1 transparent PNG: the picture the thumbnail reads.
_FIXTURE_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000b49444154789c6360000200000500017a5eab3f0000000049454e44ae426082"
)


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
    """Upload one throwaway file, then delete it."""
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
    status, _ = _raw(client, "DELETE", path, None, {})
    _record(capture, "attachment-delete", status, 204)
    _capture_thumbnail(client, capture, conversation_id)


def _capture_thumbnail(client: Client, capture: "Capture", conversation_id: str) -> None:
    """Read one uploaded picture's thumbnail live, or synthesise it."""
    features = as_object(capture.bodies["version"]).get("features")
    if not isinstance(features, list) or "library_thumbnails" not in features:
        capture.synthesise_body("attachment-thumbnail", {"status": 200})
        return
    path = f"/v1/attachments/{uuid.uuid4()}"
    status, _ = _raw(
        client,
        "PUT",
        path,
        _FIXTURE_PNG,
        {
            "X-Max-Conversation-Id": conversation_id,
            "X-Max-Filename": "fixture.png",
            "Content-Type": "image/png",
        },
    )
    if status != 201:
        raise ApiError(f"thumbnail fixture upload answered {status}, expected 201", status=status)
    try:
        status, body = _raw(client, "GET", f"{path}/thumbnail?size=small", None, {})
        if not body.startswith(b"\xff\xd8"):
            raise ApiError("attachment-thumbnail did not answer JPEG bytes", status=status)
        _record(capture, "attachment-thumbnail", status, 200)
    finally:
        _raw(client, "DELETE", path, None, {})
