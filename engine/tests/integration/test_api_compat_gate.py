"""The app/engine contract gate against the installed build (task 365).

The baseline is the build installed on the owner's devices, named by
the newest ``stable-*`` tag, and read from the tag itself:
``git show <tag>:engine/openapi.json``. Every tag carries its own
CI-verified copy, so there is no committed snapshot to regenerate
and no window where a tag push reds every engine PR (review item
11). A tag older than the ``x-max-api-version`` stamp records its
version in ``_UNSTAMPED_TAGS`` below, the one small map the gate
keeps. No tag, or the tag's file unreadable, fails naming the fix;
the gate never skips and never falls back to another baseline.

Breaking differences between the baseline and HEAD's
``engine/openapi.json`` need the API version bumped past the
baseline's, for both pairs (old app/new engine, new app/old
engine). Unclassified differences always fail: they cannot be
accepted in accepted-breaking-changes.md. What the gate cannot see
is listed once, in support.api_compat's docstring.
"""

import copy
import json
import subprocess
from pathlib import Path

from maxd.json_types import JsonObject, JsonValue
from support.api_compat import api_version_of, classify

REPO = Path(__file__).parents[3]
OPEN_FIELDS_PATH = "apps/MaxKit/Sources/MaxKit/Resources/open-response-fields.json"
#: Tags from before the schema carried x-max-api-version, and the API
#: version each speaks. Nothing else is recorded per tag.
_UNSTAMPED_TAGS: dict[str, int] = {"stable-20261212": 3}


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=False)


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected a JSON object, got {value!r}"
    return value


def _newest_stable_tag() -> str:
    """The newest stable tag, merged into HEAD or not.

    The baseline is the build installed on the owner's devices, which
    does not depend on this branch's base: a branch cut before the
    tag still ships against the installed build.
    """
    listed = _git("tag", "--list", "stable-*", "--sort=-v:refname")
    assert listed.returncode == 0, f"git tag failed: {listed.stderr.strip()}"
    tags = [line.strip() for line in listed.stdout.splitlines() if line.strip()]
    assert tags, "no stable-* tag fetched; the contract gate has no baseline (git fetch --tags)"
    return tags[0]


def _baseline(tag: str) -> tuple[JsonObject, int]:
    """The tag's own committed schema and the API version it speaks."""
    shown = _git("show", f"{tag}:engine/openapi.json")
    assert shown.returncode == 0, (
        f"cannot read engine/openapi.json at {tag}: {shown.stderr.strip()}. "
        "Fetch the tags (git fetch --tags); the gate never falls back "
        "to another baseline."
    )
    parsed: JsonValue = json.loads(shown.stdout)
    schema = _obj(parsed)
    version = api_version_of(schema)
    if version is None:
        version = _UNSTAMPED_TAGS.get(tag)
    assert version is not None, (
        f"{tag} carries no x-max-api-version stamp and is not in "
        "_UNSTAMPED_TAGS; record its API version there."
    )
    return schema, version


def _open_fields(tag: str) -> frozenset[str]:
    """Response fields the baseline app reads openly, from the tag.

    Tolerance is read from the baseline build's own tree, never
    HEAD's and never a hand-written list for a tag: the list lands in
    MaxKit with a behavioural test proving every entry, so only a
    tag whose build carries that proof excuses a new value.
    stable-20261212 predates the list, so nothing is excused against
    it; the list in HEAD starts counting from the next stable tag.
    Only the path not existing in the tag reads as empty; any other
    git failure raises (review item 12).
    """
    shown = _git("show", f"{tag}:{OPEN_FIELDS_PATH}")
    if shown.returncode != 0:
        if "does not exist in" in shown.stderr or "exists on disk, but not in" in shown.stderr:
            return frozenset()
        raise AssertionError(f"cannot read {OPEN_FIELDS_PATH} at {tag}: {shown.stderr.strip()}")
    entries: JsonValue = json.loads(shown.stdout)
    assert isinstance(entries, list)
    return frozenset(str(_obj(entry)["field"]) for entry in entries)


def _gate_failures(
    baseline: JsonObject,
    baseline_api: int,
    head: JsonObject,
    open_fields: frozenset[str],
) -> list[str]:
    differences = classify(baseline, head, open_fields)
    failures = [
        "unclassified difference, which cannot be accepted in "
        "accepted-breaking-changes.md; extend the classifier with a rule "
        f"and a test: {item.line()}"
        for item in differences
        if item.verdict == "unclassified"
    ]
    breaking = [item for item in differences if item.verdict == "breaking"]
    head_api = api_version_of(head)
    if breaking and (head_api is None or head_api <= baseline_api):
        failures += [
            "breaking difference without an API version bump past "
            f"{baseline_api} (HEAD reports {head_api}): {item.line()}"
            for item in breaking
        ]
    return failures


def test_the_newest_stable_tag_has_a_baseline() -> None:
    _baseline(_newest_stable_tag())


def test_head_against_the_stable_baseline() -> None:
    tag = _newest_stable_tag()
    baseline, baseline_api = _baseline(tag)
    parsed_head: JsonValue = json.loads(
        (REPO / "engine" / "openapi.json").read_text(encoding="utf-8")
    )
    head = _obj(parsed_head)
    failures = _gate_failures(baseline, baseline_api, head, _open_fields(tag))
    assert not failures, (
        f"contract gate against {tag} (API {baseline_api}):\n"
        + "\n".join(f"  - {failure}" for failure in failures)
        + "\nWhat this gate cannot see: support.api_compat's docstring."
    )


# Planted differences on top of the baseline schema: each class the
# gate must catch, pinned against the real baseline rather than a toy
# one, so a classifier change that stops seeing a class in the real
# shape fails here by name.


def _planted() -> tuple[JsonObject, int, JsonObject]:
    """The baseline, its API version, and a mutable copy as HEAD."""
    baseline, baseline_api = _baseline(_newest_stable_tag())
    head = copy.deepcopy(baseline)
    _obj(head.setdefault("info", {}))["x-max-api-version"] = baseline_api
    return baseline, baseline_api, head


def _component(head: JsonObject, name: str) -> JsonObject:
    return _obj(_obj(_obj(head["components"])["schemas"])[name])


def _properties(component: JsonObject) -> JsonObject:
    return _obj(component["properties"])


def test_a_planted_removed_response_field_fails_without_a_bump_and_passes_with_one() -> None:
    baseline, baseline_api, head = _planted()
    version_out = _component(head, "VersionOut")
    del _properties(version_out)["chat_queue"]
    required = version_out["required"]
    assert isinstance(required, list)
    required.remove("chat_queue")
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any("chat_queue: field removed" in failure for failure in red), red
    _obj(head["info"])["x-max-api-version"] = baseline_api + 1
    assert _gate_failures(baseline, baseline_api, head, frozenset()) == []


def test_a_planted_removed_title_field_fails() -> None:
    """Review item 1, in the real shape: ConversationOut.title was
    invisible to the classifier on 569d2c5f."""
    baseline, baseline_api, head = _planted()
    conversation = _component(head, "ConversationOut")
    del _properties(conversation)["title"]
    required = conversation["required"]
    assert isinstance(required, list)
    if "title" in required:
        required.remove("title")
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any(".title: field removed" in failure for failure in red), red


def test_a_planted_new_required_request_field_fails() -> None:
    baseline, baseline_api, head = _planted()
    body = _component(head, "CreateConversationBody")
    _properties(body)["planted_required"] = {"type": "string"}
    required = body.setdefault("required", [])
    assert isinstance(required, list)
    required.append("planted_required")
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any("planted_required: field added (required)" in failure for failure in red), red


def test_a_planted_removed_route_method_fails() -> None:
    baseline, baseline_api, head = _planted()
    del _obj(_obj(head["paths"])["/v1/activity"])["get"]
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any("GET /v1/activity: route removed" in failure for failure in red), red


def test_a_planted_new_value_on_an_unlisted_response_field_fails() -> None:
    """ConversationOut.origin is not in the open-fields list, so a new
    value breaks the baseline app, which decodes it as a closed enum."""
    baseline, baseline_api, head = _planted()
    origin = _obj(_properties(_component(head, "ConversationOut"))["origin"])
    enum = origin["enum"]
    assert isinstance(enum, list)
    enum.append("planted_origin")
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any(
        ".origin: value 'planted_origin' added" in failure and "breaking" in failure
        for failure in red
    ), red


def test_a_planted_new_value_on_a_listed_response_field_passes() -> None:
    """The same plant on a field the open-fields list names: the
    baseline build proved it decodes unknown values there (the
    MaxKit behavioural test), so the gate excuses it. The list is
    read from HEAD here only to plant against a real entry; the gate
    itself reads it from the baseline tag."""
    baseline, baseline_api, head = _planted()
    listed: JsonValue = json.loads((REPO / OPEN_FIELDS_PATH).read_text(encoding="utf-8"))
    assert isinstance(listed, list)
    open_fields = frozenset(str(_obj(entry)["field"]) for entry in listed)
    assert "GET /v1/activity response 200[].state" in open_fields
    state = _obj(_properties(_component(head, "ActivityItemOut"))["state"])
    enum = state["enum"]
    assert isinstance(enum, list)
    enum.append("planted_state")
    assert _gate_failures(baseline, baseline_api, head, open_fields) == []
    # Without the list the identical plant is breaking: the excuse
    # comes from the list, not from the classifier ignoring enums.
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any(".state: value 'planted_state' added" in failure for failure in red), red


def test_a_planted_unclassifiable_difference_fails_even_with_a_bump() -> None:
    baseline, baseline_api, head = _planted()
    version = _obj(_properties(_component(head, "VersionOut"))["engine_version"])
    version["pattern"] = "^planted"
    _obj(head["info"])["x-max-api-version"] = baseline_api + 1
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any("unclassified" in failure and "cannot be accepted" in failure for failure in red), (
        red
    )
