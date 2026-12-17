"""Old-reader/new-reader check for the library thumbnail route (task 871).

The stable engine's schema is HEAD's committed ``engine/openapi.json``
without ``GET /v1/attachments/{attachment_id}/thumbnail``, the one wire
change of PR #1131. Both directions are read with the contract gate's own
classifier:

* old app, new engine: every stable route still answers the same way, so
  the stable app decodes everything it already reads;
* new app, old engine: a stable engine answers 404 for the thumbnail
  path, so the route is breaking for the new app unless the call is
  guarded behind the ``library_thumbnails`` version feature, which the
  old engine does not list (task 871 slice 2: the grid calls it only
  then, and reads the original otherwise).
"""

import copy
import json
from pathlib import Path
from typing import cast

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_baseline as _b
from support.api_compat import classify
from support.api_compat_guarded import NO_GUARDS, Guards, capabilities
from support.api_compat_rules import NEW_APP, OLD_APP

REPO = Path(__file__).parents[3]
ROUTE = "GET /v1/attachments/{attachment_id}/thumbnail"
PATH = "/v1/attachments/{attachment_id}/thumbnail"
DOWNLOAD = "/v1/attachments/{attachment_id}"
NO_OPEN: frozenset[str] = frozenset()


def _object(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected an object, got {value!r}"
    return value


def _head() -> JsonObject:
    return cast(JsonObject, json.loads((REPO / "engine" / "openapi.json").read_text("utf-8")))


def _stable_shape(head: JsonObject) -> JsonObject:
    """What an engine from before this PR serves: HEAD without the route."""
    stable = copy.deepcopy(head)
    paths = _object(stable["paths"])
    assert PATH in paths, f"HEAD's openapi.json no longer serves {PATH}"
    del paths[PATH]
    return stable


def test_the_stable_app_reads_the_new_engine_unchanged() -> None:
    head = _head()
    differences = classify(_stable_shape(head), head, NO_OPEN, guards=NO_GUARDS)
    assert {d.verdict for d in differences if d.pair == OLD_APP} == {"compatible"}
    assert {d.detail.split(":")[0] for d in differences} == {ROUTE}, (
        "the thumbnail route must be the only wire difference"
    )
    stable_paths = _object(_stable_shape(head)["paths"])
    head_paths = _object(head["paths"])
    assert stable_paths[DOWNLOAD] == head_paths[DOWNLOAD], (
        "the original-download route the stable app reads changed"
    )


def test_the_new_app_against_the_stable_engine_needs_the_feature_guard() -> None:
    head = _head()
    stable = _stable_shape(head)
    bare = classify(stable, head, NO_OPEN, guards=NO_GUARDS)
    assert {d.verdict for d in bare if d.pair == NEW_APP} == {"breaking"}, (
        "without a guard a stable engine would 404 the new app's thumbnail call"
    )
    assert ROUTE not in _b.not_called(), "the app calls the route now; it cannot stay NOT_CALLED"
    assert _b.guarded_routes()[ROUTE] == "library_thumbnails"
    head_features = _b.head_features()
    assert "library_thumbnails" in head_features
    guarded = classify(
        stable,
        head,
        NO_OPEN,
        guards=Guards(
            entries=_b.guarded_routes(),
            head=capabilities(head, head_features),
            baseline=capabilities(stable, head_features - {"library_thumbnails"}),
        ),
    )
    assert {d.verdict for d in guarded} == {"compatible"}


def test_the_thumbnail_answer_is_bytes_a_json_reader_never_sees() -> None:
    operation = _object(_object(_object(_head()["paths"])[PATH])["get"])
    ok = _object(_object(_object(operation["responses"])["200"])["content"])
    assert set(ok) == {"image/jpeg"}
    assert _object(ok["image/jpeg"])["schema"] == {"type": "string", "format": "binary"}
    sizes = [
        _object(p)
        for p in cast(list[JsonValue], operation["parameters"])
        if _object(p)["name"] == "size"
    ]
    assert _object(sizes[0]["schema"])["default"] == "small", (
        "a caller that omits size must keep getting the small thumbnail"
    )
