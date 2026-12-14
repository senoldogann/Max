"""The guarded-routes rule's pure parts and its inputs (task 526)."""

import json

import pytest

from maxd.api.browser_teach import TEACH_FEATURE
from maxd.api.routes import VERSION_FEATURES
from maxd.json_types import JsonValue
from support import api_compat_baseline as _b
from support import api_compat_guarded as _g


def test_head_features_are_what_the_engine_lists() -> None:
    """Moving or rebuilding ``VERSION_FEATURES`` fails here, naming the path
    the gate reads, instead of reading as no features. ``TEACH_FEATURE`` is
    listed only when teaching is enabled, and ``"skills"`` only when skills
    are, and both count all the same (PR #530: the gate called the
    browser-teach routes unlisted)."""
    assert _b.head_features() == frozenset({*VERSION_FEATURES, TEACH_FEATURE, "skills"})


def test_the_list_in_head_parses_and_names_routes_head_serves() -> None:
    head: JsonValue = json.loads((_b.REPO / "engine" / "openapi.json").read_text("utf-8"))
    assert isinstance(head, dict)
    entries = _b.guarded_routes()
    assert _g.unknown_routes(entries, head) == []


def test_an_unknown_route_is_reported() -> None:
    head: dict[str, JsonValue] = {"paths": {"/v1/things": {"get": {}}}}
    entries = {"GET /v1/things": "x", "PUT /v1/things": "x", "GET /v1/thing": "x"}
    assert _g.unknown_routes(entries, head) == ["GET /v1/thing", "PUT /v1/things"]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({}, "not a JSON array"),
        ([{"route": "GET /v1/a"}], "exactly route and capability"),
        ([{"route": "GET /v1/a", "capability": ""}], "non-string"),
        ([{"route": "get /v1/a", "capability": "x"}], "is not 'METHOD"),
        ([{"route": "GET v1/a", "capability": "x"}], "is not 'METHOD"),
        (
            [{"route": "GET /v1/a", "capability": "x"}, {"route": "GET /v1/a", "capability": "y"}],
            "twice",
        ),
    ],
)
def test_a_malformed_list_fails_naming_the_entry(value: JsonValue, message: str) -> None:
    with pytest.raises(AssertionError, match=message):
        _ = _g.parse_entries(value)


def test_version_features_reads_the_literal_tuple() -> None:
    annotated = 'VERSION_FEATURES: tuple[str, ...] = ("a", "b")\n'
    assert _g.version_features(annotated) == frozenset({"a", "b"})
    assert _g.version_features('VERSION_FEATURES = ["c"]\n') == frozenset({"c"})
    assert _g.version_features("OTHER = ('a',)\n") is None


def test_version_features_refuses_a_built_tuple() -> None:
    with pytest.raises(AssertionError, match="not a literal tuple"):
        _ = _g.version_features("VERSION_FEATURES = tuple(NAMES)\n")
    with pytest.raises(AssertionError, match="other than string literals"):
        _ = _g.version_features("VERSION_FEATURES = ('a', NAME)\n")


def test_the_newest_tag_reports_its_features() -> None:
    tag = _b.newest_stable_tag()
    schema, _api = _b.baseline(tag)
    assert "message_edit" in _b.baseline_features(tag, schema)


def test_a_tag_with_features_and_no_constant_fails() -> None:
    """A tag predating ``features`` reads as none; any other missing
    constant would let a feature the old engine lists excuse a route."""
    tag = _b.newest_stable_tag()
    schema, _api = _b.baseline(tag)
    with pytest.raises(AssertionError, match="defines no VERSION_FEATURES"):
        _ = _b.baseline_features("stable-20261212", schema)
    assert _b.baseline_features("stable-20261212", {}) == frozenset()
