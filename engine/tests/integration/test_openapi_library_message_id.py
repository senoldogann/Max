"""The library listing's optional fields are readable both ways (tasks 914, 871).

The stable side is the newest ``stable-*`` tag's own committed
``engine/openapi.json`` and the optional-response table at that tag, not a
copy kept here, so the test follows the build installed on the owner's
devices.

New engine, stable app: the stable reader ignores keys it does not know and
needs each of its own fields with the same shape, so the listing a real new
engine sends must keep all of them. Old engine, new app: an engine from
before ``message_id`` (older than stable-20261217) never sends it, so the new
app's table must name it as an optional field, otherwise the new decoder
would reject that listing. Since stable-20261217 the stable side carries
``message_id`` too, so the tests check its shape, not its absence.
"""

import json
from pathlib import Path
from typing import cast

from maxd.json_types import JsonObject, JsonValue
from maxd.settings import Settings
from support import api_compat_baseline as _b
from support.attachments import png
from support.attachments_api import RecordingProvider, client_for, conversation, upload

_NEW_FIELD = "message_id"
#: Every optional listing field an older engine may leave out (task 871 adds four).
_OPTIONAL_FIELDS = ("message_id", "chat_title", "width", "height", "duration_seconds")
_OPTIONAL_ENTRIES = {f"GET /v1/library response 200[].{name}" for name in _OPTIONAL_FIELDS}


def _item_schema(schema: JsonObject) -> JsonObject:
    components = cast(JsonObject, cast(JsonObject, schema["components"])["schemas"])
    return cast(JsonObject, components["LibraryItemOut"])


def _properties(schema: JsonObject) -> JsonObject:
    return cast(JsonObject, schema["properties"])


def _required(schema: JsonObject) -> set[str]:
    return set(cast(list[str], schema["required"]))


def _head_schema() -> JsonObject:
    committed = json.loads((Path(__file__).parents[2] / "openapi.json").read_text(encoding="utf-8"))
    return _item_schema(cast(JsonObject, committed))


def test_the_stable_app_still_reads_every_field_the_new_engine_sends(tmp_path: Path) -> None:
    """New engine, stable app: every key the stable listing required is
    still sent by a real engine with the stable shape, and ``message_id``
    stays nullable, so a reader that ignores it loses nothing."""
    stable_schema, _api = _b.baseline(_b.newest_stable_tag())
    stable = _item_schema(stable_schema)
    head = _head_schema()
    assert stable.get("additionalProperties") is not False, (
        "the stable reader rejects unknown keys; message_id would break it"
    )
    for name, definition in _properties(stable).items():
        assert _properties(head).get(name) == definition, f"{name} changed shape since stable"
    assert _required(stable) <= _required(head)

    client = client_for(Settings(data_dir=tmp_path), RecordingProvider())
    upload(client, conversation(client), png(2, 2, False), "photo.png")
    listing = client.get("/v1/library?limit=5")
    assert listing.status_code == 200
    items = cast(list[JsonObject], listing.json())
    assert items, "the upload did not reach the listing"
    for item in items:
        assert _required(stable) <= set(item), "a key the stable app requires is missing"
        assert set(item) == _required(head)
        assert item[_NEW_FIELD] is None or isinstance(item[_NEW_FIELD], str)
        assert item["width"] == 2 and item["height"] == 2


def test_this_build_reads_the_listing_the_stable_engine_wrote() -> None:
    """Stable engine, new app: every key the stable listing requires is
    one this build reads, and an engine older than ``message_id`` sends no
    such key, so the new app's optional-field table must list it or the
    Swift decoder would treat that listing as malformed."""
    stable_schema, _api = _b.baseline(_b.newest_stable_tag())
    stable_item: JsonObject = {name: "x" for name in _required(_item_schema(stable_schema))}
    assert set(stable_item) <= _required(_head_schema())
    table_path = _b.REPO / _b.OPTIONAL_FIELDS_PATH
    table = cast(list[JsonValue], json.loads(table_path.read_text(encoding="utf-8")))
    listed = {str(cast(JsonObject, row)["field"]) for row in table}
    assert listed >= _OPTIONAL_ENTRIES
