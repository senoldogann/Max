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
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_guarded as _g
from support.api_compat import api_version_of

REPO = Path(__file__).parents[3]
OPEN_FIELDS_PATH = "apps/MaxKit/Sources/MaxKit/Resources/open-response-fields.json"
OPTIONAL_FIELDS_PATH = "apps/MaxKit/Sources/MaxKit/Resources/optional-response-fields.json"
LIVE_SCHEMA_PATH = "engine/live-schema.json"
GUARDED_ROUTES_PATH = "apps/MaxKit/Sources/MaxKit/Resources/guarded-routes.json"
#: Where the engine names its ``features`` (``VERSION_FEATURES``); moving
#: the constant fails test_api_compat_guarded until this path follows it.
FEATURES_SOURCE_PATH = "engine/src/maxd/api/routes.py"
#: HEAD's table of the routes no app calls (``NOT_CALLED``), proven by
#: tests/unit/test_decode_fixture_table.py against the MaxKit sources.
DECODE_TABLE_PATH = "engine/scripts/decode_fixture_table.py"
#: Tags from before the schema carried x-max-api-version, and the API
#: version each speaks. Nothing else is recorded per tag.
_UNSTAMPED_TAGS: dict[str, int] = {"stable-20261212": 3}


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    # LC_ALL=C: open_fields matches git's English stderr, which a
    # gettext-built git would localise (round-2 finding 9).
    env = {**os.environ, "LC_ALL": "C"}
    try:
        return subprocess.run(
            ["git", *args],
            cwd=REPO,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            env=env,
        )
    except OSError as error:
        # No git on PATH: the gate fails naming the command and what
        # to do, and the header hook, which runs before every test,
        # reports it and does not stop the run (round-5 finding 1).
        raise AssertionError(
            f"git {' '.join(args)} could not be run ({type(error).__name__}: {error}); "
            "install git or put it on PATH, the contract gate reads its "
            "baseline with git"
        ) from error
    except UnicodeDecodeError as error:
        raise AssertionError(
            f"git {' '.join(args)} output is not UTF-8 ({error}); "
            "check the stable tag names and the files at the tag, the "
            "contract gate reads them as UTF-8 text"
        ) from error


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


def _json_object_at(tag: str, path: str, text: str) -> JsonObject:
    """``text`` as a JSON object, or an assertion naming the next step."""
    try:
        parsed: JsonValue = json.loads(text)
    except (ValueError, RecursionError) as error:
        # ValueError covers JSONDecodeError and an integer past
        # Python's digit limit; RecursionError a file nested too
        # deep to parse. Either hand-made input is reported here
        # instead of stopping pytest with an INTERNALERROR
        # (task 472 item 3).
        raise AssertionError(
            f"{path} at {tag} is not JSON ({error}); "
            "fetch the tags (git fetch --tags) and check the tag"
        ) from error
    assert isinstance(parsed, dict), (
        f"{path} at {tag} is not a JSON object; fetch the tags (git fetch --tags) and check the tag"
    )
    return parsed


def baseline(tag: str) -> tuple[JsonObject, int]:
    """The tag's own committed schema and the API version it speaks."""
    shown = _git("show", f"{tag}:engine/openapi.json")
    assert shown.returncode == 0, (
        f"cannot read engine/openapi.json at {tag}: {shown.stderr.strip()}. "
        "Fetch the tags (git fetch --tags); the gate never falls back "
        "to another baseline."
    )
    schema = _json_object_at(tag, "engine/openapi.json", shown.stdout)
    version = api_version_of(schema)
    if version is None:
        version = _UNSTAMPED_TAGS.get(tag)
    assert version is not None, (
        f"{tag} carries no x-max-api-version stamp and is not in "
        "_UNSTAMPED_TAGS; record its API version there."
    )
    return schema, version


def live_baseline(tag: str) -> JsonObject | None:
    """The tag's own live-socket schema, or None before it existed.

    ``engine/live-schema.json`` lands with task 391, so a tag older
    than it (stable-20261213 and before) has no live baseline and
    the gate compares only ``openapi.json`` against it, the way
    ``open_fields`` reads empty for a tag predating its list; the
    live comparison starts counting from the first stable tag that
    carries the file. Only the path not existing in the tag reads
    as None; any other git failure raises.
    """
    shown = _git("show", f"{tag}:{LIVE_SCHEMA_PATH}")
    if shown.returncode != 0:
        if "does not exist in" in shown.stderr or "exists on disk, but not in" in shown.stderr:
            return None
        raise AssertionError(f"cannot read {LIVE_SCHEMA_PATH} at {tag}: {shown.stderr.strip()}")
    return _json_object_at(tag, LIVE_SCHEMA_PATH, shown.stdout)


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


def new_app_optional_fields() -> frozenset[str]:
    """Response fields HEAD's app decodes as optional (task 530).

    Read from this checkout, never the tag: the pair it excuses is the
    new app with the old engine, and the new app is HEAD. The list has
    the open-response-fields shape (``field``, ``type``), and MaxKit's
    ``OptionalResponseFieldsTests`` decodes each listed row with the
    field absent, failing an entry it has no check for. A missing file
    reads as empty, the strict side.
    """
    path = REPO / OPTIONAL_FIELDS_PATH
    if not path.exists():
        return frozenset()
    entries: JsonValue = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(entries, list), f"{OPTIONAL_FIELDS_PATH} is not a JSON array"
    fields = frozenset(str(_obj(entry)["field"]) for entry in entries)
    misplaced = sorted(field for field in fields if " response " not in field)
    assert not misplaced, f"{OPTIONAL_FIELDS_PATH} lists fields outside a response: {misplaced}"
    return fields


def guarded_routes() -> dict[str, str]:
    """HEAD's guarded-routes list, route -> capability (task 526).

    Read from HEAD, not the tag: the guard lives in the new app, which is
    the side that calls the route, and MaxKit's GuardedRoutesTests proves
    every entry in the same build.
    """
    parsed: JsonValue = json.loads((REPO / GUARDED_ROUTES_PATH).read_text(encoding="utf-8"))
    return _g.parse_entries(parsed)


def _module_path(module: str) -> str:
    return "engine/src/" + module.replace(".", "/") + ".py"


def head_features() -> frozenset[str]:
    """The feature names HEAD's engine can list on ``GET /v1/version``:
    ``VERSION_FEATURES`` and the names the route adds when enabled."""
    source = (REPO / FEATURES_SOURCE_PATH).read_text(encoding="utf-8")
    names = _g.version_features(source)
    assert names is not None, f"{FEATURES_SOURCE_PATH} no longer defines VERSION_FEATURES"
    found = _g.conditional_features(source)
    assert found is not None, f"{FEATURES_SOURCE_PATH} no longer builds VersionOut(features=...)"
    return names | _g.resolve_features(
        source, found, lambda module: (REPO / _module_path(module)).read_text(encoding="utf-8")
    )


def _tag_conditional_features(tag: str, source: str) -> frozenset[str]:
    """The names the tag's version route adds beside ``VERSION_FEATURES``."""
    found = _g.conditional_features(source)
    if found is None:
        return frozenset()

    def read(module: str) -> str:
        shown = _git("show", f"{tag}:{_module_path(module)}")
        assert shown.returncode == 0, f"cannot read {module} at {tag}: {shown.stderr.strip()}"
        return shown.stdout

    return _g.resolve_features(source, found, read)


def not_called() -> frozenset[str]:
    """HEAD's routes no app calls, as ``"METHOD /path"``."""
    return _g.not_called_routes((REPO / DECODE_TABLE_PATH).read_text(encoding="utf-8"))


def baseline_features(tag: str, schema: JsonObject) -> frozenset[str]:
    """The feature names the tag's engine lists, read from its source.

    Empty only when the tag's version answer has no ``features`` field at
    all. A tag whose answer has one but whose source path or constant is
    missing fails: reading it as empty would let a feature the old engine
    already lists excuse a route it does not serve.
    """
    shown = _git("show", f"{tag}:{FEATURES_SOURCE_PATH}")
    missing = "does not exist in" in shown.stderr or "exists on disk, but not in" in shown.stderr
    if shown.returncode != 0 and not missing:
        raise AssertionError(f"cannot read {FEATURES_SOURCE_PATH} at {tag}: {shown.stderr.strip()}")
    names = _g.version_features(shown.stdout) if shown.returncode == 0 else None
    if names is not None:
        return names | _tag_conditional_features(tag, shown.stdout)
    assert "features" not in _g.capabilities(schema, frozenset()).fields, (
        f"{tag}'s version answer has features but {FEATURES_SOURCE_PATH} at the tag defines "
        "no VERSION_FEATURES; read them from where that tag defines them"
    )
    return frozenset()


def guards(tag: str, baseline_schema: JsonObject, head_schema: JsonObject) -> _g.Guards:
    """The guarded-routes rule's inputs for the gate against ``tag``."""
    return _g.Guards(
        guarded_routes(),
        _g.capabilities(head_schema, head_features()),
        _g.capabilities(baseline_schema, baseline_features(tag, baseline_schema)),
        not_called(),
    )


NO_BASELINE_LINE = "contract gate baseline: none"


def chosen_baseline_line(tag: str, api: int) -> str:
    """The header line naming the baseline (round-4 finding 1).

    A mistyped-but-real tag date can win the baseline choice, so the
    chosen tag must show in every CI log, green or red; a passing
    test's print output never reaches it.
    """
    return f"contract gate baseline: {tag} (API {api})"


def unreadable_baseline_line(reason: str) -> str:
    """The header line when the baseline cannot be chosen or read."""
    return f"contract gate baseline: {reason}"


def header_line_for(tags: list[str], read: Callable[[str], tuple[JsonObject, int]]) -> str:
    """The header line for these stable tags; never raises.

    The tag is chosen by ``select_stable_tag``, the gate's own
    selection, and its API comes from ``read`` (the gate's
    ``baseline``). No tag reads ``none``; a tag the selection
    refuses, or a baseline ``read`` cannot give, carries the error
    text naming it. The gate test is what fails in those cases, not
    every run.
    """
    if not tags:
        return NO_BASELINE_LINE
    try:
        tag = select_stable_tag(tags)
        _schema, api = read(tag)
    except AssertionError as error:
        return unreadable_baseline_line(str(error))
    return chosen_baseline_line(tag, api)


def header_line() -> str:
    """The header line for this checkout; never raises."""
    try:
        tags = list_stable_tags()
    except AssertionError as error:
        return unreadable_baseline_line(str(error))
    return header_line_for(tags, baseline)
