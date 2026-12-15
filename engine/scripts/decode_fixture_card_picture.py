"""The card-picture capture (task 626).

No route creates a card picture: only a ``present_items`` fetch
stores one, and that fetch is https-only, gate-checked and aimed at
a third-party host, so the seeded engine cannot be driven to make
one. The capture therefore plants one picture through the media
store itself, exactly as a fetch would leave it, then reads it back
live over ``GET /v1/media/{media_id}`` and records the status only,
as every void route's fixture does. The read is strict: an engine
that lists ``card_media`` must answer 200 with the planted bytes
under their stored type, or the capture fails.

An engine without the feature (the baseline tag predates it)
synthesises the fixture, marked as such, as the browser-teach
capture does; the media store is imported only where the feature is
listed, so the capture still runs against that baseline.
"""

import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from decode_fixture_table import ROUTES
from upgrade_client import ApiError, Client
from upgrade_json import as_object

if TYPE_CHECKING:
    from decode_fixture_routes import Capture

#: A real 1x1 transparent PNG: the bytes a fetch would have stored.
_FIXTURE_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000b49444154789c6360000200000500017a5eab3f0000000049454e44ae426082"
)
#: The address the planted picture stands for; never fetched, kept
#: only as its hash, as every stored picture's address is.
_FIXTURE_URL = "https://example.invalid/fixture-card.png"


def _plant(data_dir: Path) -> str:
    """Store the fixture picture as a fetch would; answer its media id."""
    from maxd.settings import Settings
    from maxd.store.media import MediaStore

    settings = Settings(data_dir=data_dir, test_mode=True)
    store = MediaStore(settings.database_path, settings.media_dir)
    return store.save(_FIXTURE_URL, _FIXTURE_PNG, "image/png", datetime.now(UTC))


def capture_card_picture(client: Client, capture: "Capture", data_dir: Path) -> None:
    """Read one stored card picture live, or synthesise it on a baseline."""
    features = as_object(capture.bodies["version"]).get("features")
    if not isinstance(features, list) or "card_media" not in features:
        capture.synthesise_body("card-picture", {"status": 200})
        return
    path = f"/v1/media/{_plant(data_dir)}"
    request = urllib.request.Request(client.base_url + path, method="GET")
    for name, value in client.headers(client.token).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            status, body = response.status, response.read()
            media_type = response.headers.get_content_type()
            nosniff = response.headers.get("X-Content-Type-Options")
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        raise ApiError(f"GET {path} -> {error.code}: {detail}", status=error.code) from error
    if status != 200:
        raise ApiError(f"card-picture answered {status}, expected 200", status=status)
    if body != _FIXTURE_PNG:
        raise ApiError(f"card-picture answered {len(body)} bytes, not the stored picture")
    if media_type != "image/png" or nosniff != "nosniff":
        raise ApiError(f"card-picture answered {media_type} with nosniff={nosniff!r}")
    route = next(item for item in ROUTES if item.name == "card-picture")
    capture.record(route, status, {"status": status})
