"""The contract gate's baseline: the newest ``stable-*`` tag and
what is read from it (task 365).

Shared by the gate test and the ``pytest_report_header`` hook in
``tests/conftest.py``, so the header line naming the baseline in
every CI log comes from the same selection the gate uses, never a
second implementation (PR #333 re-check round 4).
"""

import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

from maxd.json_types import JsonObject, JsonValue
from support.api_compat import api_version_of

REPO = Path(__file__).parents[3]
OPEN_FIELDS_PATH = "apps/MaxKit/Sources/MaxKit/Resources/open-response-fields.json"
#: Tags from before the schema carried x-max-api-version, and the API
#: version each speaks. Nothing else is recorded per tag.
_UNSTAMPED_TAGS: dict[str, int] = {"stable-20261212": 3}


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    # LC_ALL=C: open_fields matches git's English stderr, which a
    # gettext-built git would localise (round-2 finding 9).
    env = {**os.environ, "LC_ALL": "C"}
    return subprocess.run(
        ["git", *args], cwd=REPO, capture_output=True, text=True, check=False, env=env
    )


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected a JSON object, got {value!r}"
    return value


_STABLE_TAG = re.compile(r"stable-([0-9]{8})(?:-([1-9][0-9]*))?")


def select_stable_tag(tags: list[str]) -> str:
    """The newest ``stable-YYYYMMDD[-N]`` name, by date then counter.

    Any other ``stable-*`` name fails, naming it: a version sort
    over every name put ``stable-test`` above ``stable-20261212``,
    so a stray tag silently became the baseline and the real
    differences vanished (round-2 finding 2). The date must be a
    real one and the counter has no leading zeros: an impossible
    date such as ``stable-20261399`` also won the choice, and
    ``-007`` tied ``-7`` (round-3 finding 2). Digits are [0-9]:
    ``\\d`` also matches non-ASCII digits, which ``int()`` reads
    (round-4 nit). No "not later than tomorrow" rule: this stays
    a pure function, and the pytest header names the chosen tag
    instead.
    """
    assert tags, "no stable-* tag fetched; the contract gate has no baseline (git fetch --tags)"
    dated: list[tuple[str, int, str]] = []
    for tag in tags:
        match = _STABLE_TAG.fullmatch(tag)
        assert match is not None, (
            f"{tag} is not a stable-YYYYMMDD[-N] tag; rename or delete it, "
            "the contract gate cannot tell whether it names an installed build"
        )
        try:
            datetime.strptime(match.group(1), "%Y%m%d")
        except ValueError as error:
            raise AssertionError(
                f"{tag} is not a stable-YYYYMMDD[-N] tag with a real date; "
                "rename or delete it, the contract gate cannot tell whether "
                "it names an installed build"
            ) from error
        dated.append((match.group(1), int(match.group(2) or 0), tag))
    return max(dated)[2]


def list_stable_tags() -> list[str]:
    listed = _git("tag", "--list", "stable-*")
    assert listed.returncode == 0, f"git tag failed: {listed.stderr.strip()}"
    return [line.strip() for line in listed.stdout.splitlines() if line.strip()]


def newest_stable_tag() -> str:
    """The newest stable tag, merged into HEAD or not.

    The baseline is the build installed on the owner's devices, which
    does not depend on this branch's base: a branch cut before the
    tag still ships against the installed build.
    """
    return select_stable_tag(list_stable_tags())


def baseline(tag: str) -> tuple[JsonObject, int]:
    """The tag's own committed schema and the API version it speaks."""
    shown = _git("show", f"{tag}:engine/openapi.json")
    assert shown.returncode == 0, (
        f"cannot read engine/openapi.json at {tag}: {shown.stderr.strip()}. "
        "Fetch the tags (git fetch --tags); the gate never falls back "
        "to another baseline."
    )
    try:
        parsed: JsonValue = json.loads(shown.stdout)
    except json.JSONDecodeError as error:
        raise AssertionError(
            f"engine/openapi.json at {tag} is not JSON ({error}); "
            "fetch the tags (git fetch --tags) and check the tag"
        ) from error
    schema = _obj(parsed)
    version = api_version_of(schema)
    if version is None:
        version = _UNSTAMPED_TAGS.get(tag)
    assert version is not None, (
        f"{tag} carries no x-max-api-version stamp and is not in "
        "_UNSTAMPED_TAGS; record its API version there."
    )
    return schema, version


def open_fields(tag: str) -> frozenset[str]:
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
    try:
        entries: JsonValue = json.loads(shown.stdout)
    except json.JSONDecodeError as error:
        raise AssertionError(f"{OPEN_FIELDS_PATH} at {tag} is not JSON ({error})") from error
    assert isinstance(entries, list)
    return frozenset(str(_obj(entry)["field"]) for entry in entries)


def baseline_header_line(tag: str | None, api: int | None, reason: str | None = None) -> str:
    """The one header line naming the baseline (round-4 finding 1).

    Pure: the chosen tag and its API, or the reason there is none,
    in; text out. A mistyped-but-real tag date can win the baseline
    choice, so the chosen tag must show in every CI log, green or
    red; a passing test's print output never reaches it.
    """
    if reason is not None:
        return f"contract gate baseline: {reason}"
    if tag is None:
        return "contract gate baseline: none"
    return f"contract gate baseline: {tag} (API {api})"


def header_line() -> str:
    """The header line for this checkout; never raises.

    No stable tag reads ``none``; a tag the selection refuses (or a
    baseline that cannot be read) carries the error text naming it.
    The gate test is what fails in those cases, not every run.
    """
    try:
        tags = list_stable_tags()
        if not tags:
            return baseline_header_line(None, None)
        tag = select_stable_tag(tags)
        _schema, api = baseline(tag)
    except AssertionError as error:
        return baseline_header_line(None, None, str(error))
    return baseline_header_line(tag, api)
