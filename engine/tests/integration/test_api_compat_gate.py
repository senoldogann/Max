"""The app/engine contract gate against the installed build (task 365).

The baseline snapshot is the build installed on the owner's devices,
named by the newest ``stable-*`` tag:
``engine/tests/support/openapi_baselines/<tag>.json`` with a
``<tag>.provenance.json`` note (tag, commit, API version, sha256, the
command that made it). After each release install the lead regenerates
it from a checkout of the new tag — from ``engine/`` there, one
command::

    uv run python scripts/generate_openapi.py \\
        tests/support/openapi_baselines/stable-YYYYMMDD.json

— and opens a small PR replacing the previous snapshot and provenance.
A newest tag with no committed snapshot fails here: that is the
forgotten-snapshot hole this gate exists to close.

Breaking differences between the snapshot and HEAD's
``engine/openapi.json`` need the API version bumped past the
snapshot's, for both pairs (old app/new engine, new app/old engine).
Unclassified differences always fail: they cannot be accepted in
accepted-breaking-changes.md. What the gate cannot see is in
support.api_compat's docstring and in every failure message here, so
green never reads as "compatible".
"""

import copy
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from support.api_compat import api_version_of, classify

REPO = Path(__file__).parents[3]
BASELINES = Path(__file__).parents[1] / "support" / "openapi_baselines"
OPEN_FIELDS_PATH = "apps/MaxKit/Sources/MaxKit/Resources/open-response-fields.json"

CANNOT_SEE = (
    "This gate cannot see: a changed meaning with the same type, the "
    "live socket (/v1/live is not in openapi.json; task 391), error "
    "statuses and codes (401, 403 needs_device_proof/needs_device_key, "
    "426, the X-Max-API header), or omitted versus null."
)


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=False)


def _newest_stable_tag() -> str:
    """The newest stable tag, merged into HEAD or not.

    The snapshot is the build installed on the owner's devices, which
    does not depend on this branch's base: a branch cut before the
    tag still ships against the installed build. A tag newer than
    the committed snapshot therefore reds the gate until the lead's
    regeneration PR lands.
    """
    listed = _git("tag", "--list", "stable-*", "--sort=-v:refname")
    assert listed.returncode == 0, f"git tag failed: {listed.stderr.strip()}"
    tags = [line.strip() for line in listed.stdout.splitlines() if line.strip()]
    assert tags, "no stable-* tag fetched; the contract gate has no baseline (git fetch --tags)"
    return tags[0]


def _baseline(tag: str) -> tuple[dict[str, Any], int]:
    """The committed snapshot for ``tag`` and the API version it speaks.

    The snapshot is generated from the tag with the tag's own
    generator, never hand-edited: the provenance sha256 must match
    the file, and a snapshot carrying ``info.x-max-api-version``
    must agree with the provenance API version. Snapshots from tags
    before the stamp existed (stable-20261212) record the version in
    the provenance note alone.
    """
    snapshot = BASELINES / f"{tag}.json"
    provenance_path = BASELINES / f"{tag}.provenance.json"
    assert snapshot.is_file() and provenance_path.is_file(), (
        f"no committed baseline snapshot for {tag} at {snapshot}. After the "
        "release install, regenerate it from a checkout of the tag (from "
        f"engine/ there): uv run python scripts/generate_openapi.py "
        f"tests/support/openapi_baselines/{tag}.json — then open a small PR "
        "replacing the previous snapshot and its provenance note."
    )
    raw = snapshot.read_bytes()
    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    assert provenance["tag"] == tag, f"{provenance_path} names {provenance['tag']}, not {tag}"
    assert hashlib.sha256(raw).hexdigest() == provenance["sha256"], (
        f"{snapshot} does not match its provenance sha256; regenerate it from "
        f"{tag} instead of editing it by hand"
    )
    schema = json.loads(raw)
    version = provenance["api_version"]
    assert isinstance(version, int)
    stamped = api_version_of(schema)
    assert stamped is None or stamped == version, (
        f"{snapshot} stamps API {stamped} but its provenance says {version}"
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
    """
    shown = _git("show", f"{tag}:{OPEN_FIELDS_PATH}")
    if shown.returncode != 0:
        return frozenset()
    entries = json.loads(shown.stdout)
    return frozenset(str(entry["field"]) for entry in entries)


def _gate_failures(
    baseline: dict[str, Any],
    baseline_api: int,
    head: dict[str, Any],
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
    head = json.loads((REPO / "engine" / "openapi.json").read_text(encoding="utf-8"))
    failures = _gate_failures(baseline, baseline_api, head, _open_fields(tag))
    assert not failures, (
        f"contract gate against {tag} (API {baseline_api}):\n"
        + "\n".join(f"  - {failure}" for failure in failures)
        + f"\n{CANNOT_SEE}"
    )


# Planted differences on top of the committed snapshot: each class the
# gate must catch, pinned against the real baseline schema rather than
# a toy one, so a classifier change that stops seeing a class in the
# real shape fails here by name.


def _planted() -> tuple[dict[str, Any], int, dict[str, Any]]:
    """The snapshot, its API version, and a mutable copy as HEAD."""
    baseline, baseline_api = _baseline(_newest_stable_tag())
    head = copy.deepcopy(baseline)
    head.setdefault("info", {})["x-max-api-version"] = baseline_api
    return baseline, baseline_api, head


def _component(head: dict[str, Any], name: str) -> dict[str, Any]:
    component: dict[str, Any] = head["components"]["schemas"][name]
    return component


def test_a_planted_removed_response_field_fails_without_a_bump_and_passes_with_one() -> None:
    baseline, baseline_api, head = _planted()
    version_out = _component(head, "VersionOut")
    del version_out["properties"]["chat_queue"]
    version_out["required"].remove("chat_queue")
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any("chat_queue: field removed" in failure for failure in red), red
    head["info"]["x-max-api-version"] = baseline_api + 1
    assert _gate_failures(baseline, baseline_api, head, frozenset()) == []


def test_a_planted_new_required_request_field_fails() -> None:
    baseline, baseline_api, head = _planted()
    body = _component(head, "CreateConversationBody")
    body["properties"]["planted_required"] = {"type": "string"}
    body.setdefault("required", []).append("planted_required")
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any("planted_required: field added (required)" in failure for failure in red), red


def test_a_planted_removed_route_method_fails() -> None:
    baseline, baseline_api, head = _planted()
    del head["paths"]["/v1/activity"]["get"]
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any("GET /v1/activity: route removed" in failure for failure in red), red


def test_a_planted_new_value_on_an_unlisted_response_field_fails() -> None:
    """ConversationOut.origin is not in the open-fields list, so a new
    value breaks the baseline app, which decodes it as a closed enum."""
    baseline, baseline_api, head = _planted()
    _component(head, "ConversationOut")["properties"]["origin"]["enum"].append("planted_origin")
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
    listed = json.loads((REPO / OPEN_FIELDS_PATH).read_text(encoding="utf-8"))
    open_fields = frozenset(str(entry["field"]) for entry in listed)
    assert "GET /v1/activity response 200[].state" in open_fields
    _component(head, "ActivityItemOut")["properties"]["state"]["enum"].append("planted_state")
    assert _gate_failures(baseline, baseline_api, head, open_fields) == []
    # Without the list the identical plant is breaking: the excuse
    # comes from the list, not from the classifier ignoring enums.
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any(".state: value 'planted_state' added" in failure for failure in red), red


def test_a_planted_unclassifiable_difference_fails_even_with_a_bump() -> None:
    baseline, baseline_api, head = _planted()
    _component(head, "VersionOut")["properties"]["engine_version"]["pattern"] = "^planted"
    head["info"]["x-max-api-version"] = baseline_api + 1
    red = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any("unclassified" in failure and "cannot be accepted" in failure for failure in red), (
        red
    )
