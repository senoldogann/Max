"""The contract gate's reading of features added when enabled, and of the
routes no app calls (PR #530 re-check).

Main added the browser-teach routes behind ``TEACH_FEATURE``, which the
version route lists only when teaching is enabled, and ``POST
/v1/runs/{run_id}/resume``, which no app calls yet. The gate read only
``VERSION_FEATURES`` and knew no uncalled routes, so it called all six
breaking for the new app against the stable engine.
"""

import pytest

from support import api_compat_baseline as _b
from support import api_compat_guarded as _g
from support.api_compat_rules import NEW_APP, OLD_APP

_TEACH = """
from maxd.api.browser_teach import TEACH_FEATURE

VERSION_FEATURES = ("a",)

def router(teach_enabled, skills_enabled):
    return VersionOut(
        api_version=3,
        features=[
            *VERSION_FEATURES,
            *([TEACH_FEATURE] if teach_enabled else []),
            *(["skills"] if skills_enabled else []),
        ],
    )
"""


def test_conditional_features_reads_names_and_literals_not_conditions() -> None:
    found = _g.conditional_features(_TEACH)
    assert found == (frozenset({"skills"}), frozenset({"TEACH_FEATURE"}))
    either = "VersionOut(features=[*VERSION_FEATURES, T] if on else list(VERSION_FEATURES))\n"
    assert _g.conditional_features(either) == (frozenset(), frozenset({"T"}))
    assert _g.conditional_features("VersionOut(features=list(VERSION_FEATURES))\n") == (
        frozenset(),
        frozenset(),
    )
    assert _g.conditional_features("VersionOut(api_version=3)\n") is None


def test_conditional_features_refuses_what_it_cannot_read() -> None:
    with pytest.raises(AssertionError, match="cannot read"):
        _ = _g.conditional_features("VersionOut(features=names())\n")
    with pytest.raises(AssertionError, match="more than one"):
        _ = _g.conditional_features("VersionOut(features=[])\nVersionOut(features=[])\n")


def test_resolve_features_reads_constants_here_and_imported() -> None:
    modules = {"maxd.api.browser_teach": 'TEACH_FEATURE = "browser_teach"\n'}
    found = _g.conditional_features(_TEACH)
    assert found is not None
    assert _g.resolve_features(_TEACH, found, modules.__getitem__) == frozenset(
        {"skills", "browser_teach"}
    )
    local = 'LOCAL: str = "local_feature"\nVersionOut(features=[LOCAL])\n'
    local_found = _g.conditional_features(local)
    assert local_found is not None
    assert _g.resolve_features(local, local_found, modules.__getitem__) == {"local_feature"}


def test_resolve_features_refuses_a_name_it_cannot_spell() -> None:
    source = "VersionOut(features=[flag])\n"
    found = _g.conditional_features(source)
    assert found is not None
    with pytest.raises(AssertionError, match="neither defined nor imported"):
        _ = _g.resolve_features(source, found, lambda _module: "")
    with pytest.raises(AssertionError, match="defines no string constant"):
        _ = _g.resolve_features(_TEACH, (frozenset(), frozenset({"TEACH_FEATURE"})), lambda _m: "")


def test_not_called_routes_reads_the_table() -> None:
    source = 'NOT_CALLED: dict[tuple[str, str], str] = {("POST", "/v1/x/{id}"): "unused"}\n'
    assert _g.not_called_routes(source) == {"POST /v1/x/{id}"}
    with pytest.raises(AssertionError, match="no NOT_CALLED"):
        _ = _g.not_called_routes("OTHER = 1\n")
    with pytest.raises(AssertionError, match="is not"):
        _ = _g.not_called_routes('NOT_CALLED: dict = {("post", "/v1/x"): "r"}\n')


def test_the_resume_route_moved_from_not_called_to_guarded() -> None:
    """Task 346: the app calls the resume route now, behind ``run_resume``."""
    route = "POST /v1/runs/{run_id}/resume"
    assert route not in _b.not_called()
    assert _b.guarded_routes()[route] == "run_resume"


def test_an_added_route_no_app_calls_is_compatible_for_both_pairs() -> None:
    route = "POST /v1/runs/{run_id}/resume"
    guards = _g.Guards(not_called=frozenset({route}))
    verdicts = {d.pair: d.verdict for d in _g.route_added(route, guards)}
    assert verdicts == {OLD_APP: "compatible", NEW_APP: "compatible"}
    unlisted = {d.pair: d.verdict for d in _g.route_added("POST /v1/other", guards)}
    assert unlisted == {OLD_APP: "compatible", NEW_APP: "breaking"}


def test_a_route_both_listed_and_not_called_is_reported() -> None:
    route = "GET /v1/x"
    guards = _g.Guards({route: "x", "GET /v1/y": "y"}, not_called=frozenset({route, "GET /v1/z"}))
    assert _g.listed_and_not_called(guards) == [route]
