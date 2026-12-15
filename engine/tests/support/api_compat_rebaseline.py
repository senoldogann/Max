"""The response fields re-baselined by task 530, measured once.

Every ``stable-*`` tag before task 530 published a response field with a
default as optional, though the engine always sent it. HEAD marks those
fields required (``maxd.response_model``), so against such a tag each
reads "became required", breaking for the new app. The wire did not
change: regenerating the tag's own models with the setting gives the same
fields (docs/architecture/design-gate-defaulted-fields.md).

``REBASELINED_PATH`` holds exactly those ``where`` lines, measured against
the tag it names by ``scripts/generate_rebaselined_fields.py``. The gate
excuses them, and nothing else, only while the baseline lacks the stamp
(support.api_compat_sent). A list is exact where a rule is not: a field the
tag omitted (``exclude_if``) that a later PR makes always sent, such as
``MessageOut.run_id``, stays breaking. ``test_api_compat_rebaseline`` fails
once the newest stable tag carries the stamp; then delete this module, the
file, the script, ``Context.rebaselined`` and that test.
"""

import json
from dataclasses import dataclass

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_baseline as _b
from support.api_compat import NEW_APP, classify

REBASELINED_PATH = "engine/tests/support/api_compat_rebaselined.json"
_BECAME_REQUIRED = ": became required"


@dataclass(frozen=True)
class Rebaselined:
    """The tag the fields were measured against, and the fields."""

    tag: str
    fields: frozenset[str]


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"{REBASELINED_PATH} is not a JSON object"
    return value


def read() -> Rebaselined:
    """The committed list."""
    parsed: JsonValue = json.loads((_b.REPO / REBASELINED_PATH).read_text(encoding="utf-8"))
    entries = _obj(parsed)
    fields = entries["fields"]
    assert isinstance(fields, list), f"{REBASELINED_PATH}: fields is not a JSON array"
    return Rebaselined(str(entries["tag"]), frozenset(str(field) for field in fields))


def measure(baseline: JsonObject, head: JsonObject, open_fields: frozenset[str]) -> list[str]:
    """The response fields that read "became required", breaking for the
    new app, when nothing is excused: the re-baselining candidates."""
    found: set[str] = set()
    for item in classify(baseline, head, open_fields, _b.new_app_optional_fields()):
        if (
            item.pair == NEW_APP
            and item.verdict == "breaking"
            and item.detail.endswith(_BECAME_REQUIRED)
            and " response " in item.detail
        ):
            found.add(item.detail.removesuffix(_BECAME_REQUIRED))
    return sorted(found)


def render(tag: str, fields: list[str]) -> str:
    """The file's text for a measurement."""
    return json.dumps({"tag": tag, "fields": fields}, indent=2) + "\n"
