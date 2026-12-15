"""The re-baselined response fields expire with the first stamped tag
(task 530).

Found in the review of task 530 (finding 1): a rule excusing every
response field that went from optional to required, while the baseline
predated the stamp, also excused a real break such as making the omitted
``MessageOut.run_id`` required. The gate now excuses only the fields
measured against one tag (support.api_compat_rebaseline). These tests
keep that list exact and make sure it is deleted once it has no use.
"""

import json

from maxd.json_types import JsonValue
from support import api_compat_baseline as _b
from support import api_compat_rebaseline as _rb
from support.api_compat_sent import marks_sent

_DELETE = (
    "delete engine/tests/support/api_compat_rebaselined.json, "
    "support/api_compat_rebaseline.py, scripts/generate_rebaselined_fields.py, "
    "Context.rebaselined and this test (task 530)"
)


def test_the_list_is_deleted_once_a_stable_tag_carries_the_stamp() -> None:
    tag = _b.newest_stable_tag()
    baseline, _api = _b.baseline(tag)
    assert not marks_sent(baseline), f"{tag} marks always-sent fields required; {_DELETE}"


def test_the_list_was_measured_against_the_newest_stable_tag() -> None:
    """A new unstamped tag means a new measurement: check the tag's
    regenerated models first (the design note says how), then run
    scripts/generate_rebaselined_fields.py."""
    assert _rb.read().tag == _b.newest_stable_tag()


def test_every_listed_field_is_still_a_measured_one() -> None:
    """An entry that no longer reads "became required" excuses nothing
    today but could excuse a later break on the same ``where``."""
    tag = _b.newest_stable_tag()
    baseline, _api = _b.baseline(tag)
    head: JsonValue = json.loads((_b.REPO / "engine/openapi.json").read_text(encoding="utf-8"))
    assert isinstance(head, dict)
    measured = _rb.measure(baseline, head, _b.open_fields(tag))
    stale = sorted(_rb.read().fields - set(measured))
    assert not stale, f"remove from {_rb.REBASELINED_PATH}: {stale}"
