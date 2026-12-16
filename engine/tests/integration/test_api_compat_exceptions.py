"""The contract gate's accepted exceptions (task 561).

``engine/accepted-contract-exceptions.json`` excuses breaking differences
against one baseline tag, one exact entry each (support.api_compat_exceptions).
These tests pin its narrowness: only the listed value on the listed field and
pair is excused, never an unclassified difference, never another tag, and a
stale entry fails.
"""

import copy

import pytest

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_baseline as _b
from support import api_compat_exceptions as _x
from support.api_compat import NEW_APP, OLD_APP, Difference, api_version_of, classify
from support.api_compat_gate import failures as _failures

_TAG = "stable-20261214"
_DETAIL = "GET /v1/approvals response 200[].category: value 'run_commands' added"


def _entry(tag: str = _TAG, pair: str = OLD_APP, detail: str = _DETAIL) -> _x.GateException:
    return _x.GateException(tag, pair, detail, "task 561: fixture")


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict)
    return value


def test_the_committed_list_parses_and_every_reason_names_its_task() -> None:
    entries = _x.load(_b.REPO)
    assert entries
    # Task 561's entries, plus task 830's decided-kind widening.
    assert all("task 561" in entry.reason or "task 830" in entry.reason for entry in entries)
    assert len({(e.tag, e.pair, e.detail) for e in entries}) == len(entries)


def test_only_the_exact_breaking_difference_is_excused() -> None:
    listed = Difference(OLD_APP, "breaking", _DETAIL)
    other_value = Difference(
        OLD_APP, "breaking", "GET /v1/approvals response 200[].category: value 'teleport' added"
    )
    other_pair = Difference(NEW_APP, "breaking", _DETAIL)
    unclassified = Difference(OLD_APP, "unclassified", _DETAIL)
    kept = _x.excuse([listed, other_value, other_pair, unclassified], _TAG, (_entry(),))
    assert kept == [other_value, other_pair, unclassified]


def test_an_entry_for_another_tag_excuses_nothing_and_is_not_stale() -> None:
    listed = Difference(OLD_APP, "breaking", _DETAIL)
    entries = (_entry(tag="stable-20990101"),)
    assert _x.excuse([listed], _TAG, entries) == [listed]
    assert _x.stale([], _TAG, entries) == []


def test_an_entry_matching_no_breaking_difference_fails_as_stale() -> None:
    stale = _x.stale([Difference(OLD_APP, "compatible", _DETAIL)], _TAG, (_entry(),))
    assert len(stale) == 1 and "drop the entry" in stale[0], stale


@pytest.mark.parametrize(
    "raw",
    [
        {"tag": _TAG, "pair": OLD_APP, "detail": _DETAIL},
        [{"tag": _TAG, "pair": OLD_APP, "detail": _DETAIL}],
        [{"tag": _TAG, "pair": OLD_APP, "detail": _DETAIL, "reason": "because"}],
        [{"tag": _TAG, "pair": OLD_APP, "detail": "", "reason": "task 561"}],
        [{"tag": _TAG, "pair": OLD_APP, "detail": _DETAIL, "reason": "task 561", "x": "y"}],
    ],
)
def test_a_malformed_list_fails(raw: JsonValue) -> None:
    with pytest.raises(AssertionError):
        _ = _x.parse(raw)


def test_a_planted_unlisted_value_still_fails_with_the_committed_list() -> None:
    """A value the committed list does not name still fails with the list
    loaded, naming that value only. Planted in an approval field the
    baseline app does not read openly: since stable-20261215 (task 580)
    the category fields are open, so a new category is no longer
    breaking and could not show the list failing to excuse it."""
    tag = _b.newest_stable_tag()
    baseline, baseline_api = _b.baseline(tag)
    head: JsonObject = copy.deepcopy(baseline)
    _obj(head.setdefault("info", {}))["x-max-api-version"] = baseline_api
    kind = _obj(_obj(_obj(head["components"])["schemas"])["DecidedCredentialKind"])
    enum = kind["enum"]
    assert isinstance(enum, list)
    enum.append("planted_kind")
    differences = classify(baseline, head, _b.open_fields(tag))
    entries = _x.load(_b.REPO)
    red = _failures(_x.excuse(differences, tag, entries), baseline_api, api_version_of(head))
    assert any("'planted_kind' added" in failure for failure in red), red
    assert not any("run_commands" in failure for failure in red), red
