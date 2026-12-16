"""The app/engine contract gate against the installed build (task 365).

The baseline is the build installed on the owner's devices, named by
the newest ``stable-*`` tag, and read from the tag itself:
``git show <tag>:engine/openapi.json``. Every tag carries its own
CI-verified copy, so there is no committed snapshot to regenerate
and no window where a tag push reds every engine PR (review item
11). A tag older than the ``x-max-api-version`` stamp records its
version in ``_UNSTAMPED_TAGS`` in support.api_compat_baseline, the
one small map the gate keeps; that module also builds the pytest
header line naming the chosen tag on every run. No tag, or the
tag's file unreadable, fails naming the fix; the gate never skips
and never falls back to another baseline.

Breaking differences between the baseline and HEAD's
``engine/openapi.json`` need the API version bumped past the
baseline's, for both pairs (old app/new engine, new app/old
engine). The live socket's JSON messages (``engine/live-schema.json``,
task 391) compare the same way once the baseline tag carries that
file; a tag predating it has no live baseline, so the comparison
starts with the first stable tag that does. Unclassified
differences always fail: they cannot be accepted in
accepted-breaking-changes.md. What the gate cannot see is listed
once, in support.api_compat's docstring.
"""

import copy
import json
import os
import subprocess
from pathlib import Path

import pytest

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_baseline as _b
from support import api_compat_exceptions as _x
from support import api_compat_guarded as _g
from support.api_compat import api_version_of, classify, classify_live
from support.api_compat_gate import failures as _failures


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected a JSON object, got {value!r}"
    return value


def _gate_failures(
    baseline: JsonObject,
    baseline_api: int,
    head: JsonObject,
    open_fields: frozenset[str],
) -> list[str]:
    return _failures(classify(baseline, head, open_fields), baseline_api, api_version_of(head))


def test_the_newest_stable_tag_has_a_baseline() -> None:
    _b.baseline(_b.newest_stable_tag())


def test_every_run_names_the_baseline_this_gate_uses(pytestconfig: pytest.Config) -> None:
    """Round-5 finding 2: the header hook is wired to the gate's own
    selection and baseline, so the first lines of every run name the
    tag this file compares against."""
    tag = _b.newest_stable_tag()
    expected = _b.chosen_baseline_line(tag, _b.baseline(tag)[1])
    assert _b.header_line() == expected
    reported: list[str | list[str]] = pytestconfig.hook.pytest_report_header(
        config=pytestconfig, start_path=pytestconfig.rootpath
    )
    lines = [line for item in reported for line in ([item] if isinstance(item, str) else item)]
    assert expected in lines


def test_the_header_survives_a_run_without_git(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Round-5 finding 1: with no git on PATH the header says so and
    the run goes on; the gate is what fails, naming the command."""
    monkeypatch.setenv("PATH", str(tmp_path))
    line = _b.header_line()
    assert line.startswith("contract gate baseline: git tag --list stable-* could not be run")
    assert "install git or put it on PATH" in line
    with pytest.raises(AssertionError, match="install git or put it on PATH"):
        _ = _b.newest_stable_tag()


def _head_schema(path: str) -> JsonObject:
    parsed: JsonValue = json.loads((_b.REPO / path).read_text(encoding="utf-8"))
    return _obj(parsed)


def test_head_against_the_stable_baseline() -> None:
    tag = _b.newest_stable_tag()
    baseline, baseline_api = _b.baseline(tag)
    head = _head_schema("engine/openapi.json")
    open_fields = _b.open_fields(tag)
    guards = _b.guards(tag, baseline, head)
    # HEAD's own list: the new app's optional fields (task 530,
    # support.api_compat_sent).
    # Breaking differences the lead accepted against this tag (task 561).
    excepted = _x.load(_b.REPO)
    differences = classify(baseline, head, open_fields, _b.new_app_optional_fields(), guards=guards)
    seen = list(differences)
    failures = _failures(_x.excuse(differences, tag, excepted), baseline_api, api_version_of(head))
    failures += [
        f"guarded-routes.json lists {route}, which HEAD does not serve"
        for route in _g.unknown_routes(guards.entries, head)
    ]
    failures += [
        f"{route} is both in guarded-routes.json and NOT_CALLED; the app calls it, "
        "so drop it from NOT_CALLED"
        for route in _g.listed_and_not_called(guards)
    ]
    live_baseline = _b.live_baseline(tag)
    if live_baseline is not None:
        # The live socket's messages under the same classes and the
        # same bump: HEAD's live schema carries the same API stamp
        # as openapi.json (the drift test pins both to API_VERSION).
        live_head = _head_schema(_b.LIVE_SCHEMA_PATH)
        live = classify_live(live_baseline, live_head, open_fields)
        seen += live
        failures += _failures(
            _x.excuse(live, tag, excepted), baseline_api, api_version_of(live_head)
        )
    failures += _x.stale(seen, tag, excepted)
    # The chosen tag is named in the pytest header on every run
    # (tests/conftest.py), not only in the failure message below.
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
    baseline, baseline_api = _b.baseline(_b.newest_stable_tag())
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
    listed: JsonValue = json.loads((_b.REPO / _b.OPEN_FIELDS_PATH).read_text(encoding="utf-8"))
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


def _before_goal_hierarchy(baseline: JsonObject) -> JsonObject:
    """``baseline`` as an engine before subgoals: no ``parent_id`` on the goal
    schemas and no ``goal_hierarchy`` capability. The goal tests plant the
    addition against this, so they hold whichever stable tag is newest, also
    one cut after subgoals shipped."""
    older = copy.deepcopy(baseline)
    for name in ("GoalOut", "GoalPatch", "GoalSpec"):
        component = _component(older, name)
        _ = _properties(component).pop("parent_id", None)
        required = component.get("required")
        if isinstance(required, list) and "parent_id" in required:
            required.remove("parent_id")
    _ = _properties(_component(older, "VersionOut")).pop("goal_hierarchy", None)
    return older


def test_goal_parent_addition_remains_breaking_without_advertised_capability() -> None:
    planted, baseline_api, _ = _planted()
    baseline = _before_goal_hierarchy(planted)
    parsed: JsonValue = json.loads((_b.REPO / "engine" / "openapi.json").read_text())
    head = _obj(parsed)
    _ = _properties(_component(head, "VersionOut")).pop("goal_hierarchy")
    failures = _gate_failures(baseline, baseline_api, head, frozenset())
    for method in ("POST", "PATCH"):
        assert any(method + " /v1/goals" in issue and "parent_id" in issue for issue in failures)


def test_goal_capability_does_not_exempt_other_request_fields() -> None:
    planted, baseline_api, _ = _planted()
    baseline = _before_goal_hierarchy(planted)
    parsed: JsonValue = json.loads((_b.REPO / "engine" / "openapi.json").read_text())
    head = _obj(parsed)
    _properties(_component(head, "GoalSpec"))["unrelated"] = {"type": "string"}
    failures = _gate_failures(baseline, baseline_api, head, frozenset())
    assert any("POST /v1/goals request.unrelated: field added" in issue for issue in failures)


def _planted_live() -> tuple[JsonObject, int, JsonObject]:
    """The live baseline, its API version, and a mutable copy as HEAD.

    A tag predating ``engine/live-schema.json`` has no live baseline
    to plant on, so HEAD's own file stands in until the first stable
    tag carries one; the plant then proves the gate on the real
    message shapes either way (task 391).
    """
    tag = _b.newest_stable_tag()
    _baseline, baseline_api = _b.baseline(tag)
    baseline = _b.live_baseline(tag) or _head_schema(_b.LIVE_SCHEMA_PATH)
    head = copy.deepcopy(baseline)
    _obj(head.setdefault("info", {}))["x-max-api-version"] = baseline_api
    return baseline, baseline_api, head


def test_a_planted_new_required_live_client_field_fails_without_a_bump() -> None:
    """Task 391 acceptance: a new required field in a client message
    turns the gate red without a version bump, and the bump the
    openapi half uses excuses it."""
    baseline, baseline_api, head = _planted_live()
    watch = _obj(_obj(head["client_messages"])["LiveWatchMessage"])
    _properties(watch)["planted_required"] = {"type": "string"}
    required = watch.setdefault("required", [])
    assert isinstance(required, list)
    required.append("planted_required")
    red = _failures(classify_live(baseline, head, frozenset()), baseline_api, api_version_of(head))
    assert any(
        "GET /v1/live client LiveWatchMessage.planted_required: field added (required)" in failure
        for failure in red
    ), red
    _obj(head["info"])["x-max-api-version"] = baseline_api + 1
    assert (
        _failures(classify_live(baseline, head, frozenset()), baseline_api, api_version_of(head))
        == []
    )


def test_stable_tag_selection_ignores_no_stray_name() -> None:
    """Round-2 finding 2: a version sort over any stable-* name put
    stable-test above stable-20261212, so a stray tag silently
    became the baseline."""
    tags = ["stable-20261211", "stable-20261212", "stable-20261212-2", "stable-20261212-10"]
    assert _b.select_stable_tag(tags) == "stable-20261212-10"
    assert _b.select_stable_tag(["stable-20261212"]) == "stable-20261212"
    # Round-3 finding 2: an impossible date won the baseline choice
    # on patch 397, and a leading-zero or zero counter tied or beat
    # the plain tag. A year typo is a real date, so the pure
    # selection cannot refuse it without reading the clock; it wins,
    # and the gate output naming the chosen tag is what makes that
    # visible in the pytest header (tests/unit/test_api_compat_baseline.py).
    assert _b.select_stable_tag([*tags, "stable-20621212"]) == "stable-20621212"
    for stray in (
        "stable-test",
        "stable-rc1",
        "stable-2026121",
        "stable-20261212-x",
        "stable-20261399",
        "stable-20269999-1",
        "stable-20261212-007",
        "stable-20261212-0",
        # Round-4 nit: \d also matches non-ASCII digits, and int()
        # reads them, so this counter won the choice on patch 401.
        "stable-20261212-2٢",
    ):
        try:
            _b.select_stable_tag([*tags, stray])
        except AssertionError as error:
            assert stray in str(error)
        else:
            raise AssertionError(f"{stray} was accepted as a stable tag")
    try:
        _b.select_stable_tag([])
    except AssertionError as error:
        assert "git fetch --tags" in str(error)
    else:
        raise AssertionError("an empty tag list was accepted")


def test_a_planted_nullable_card_title_is_only_optional_and_nullable() -> None:
    """Round-3 finding 1, in the real shape: Card.title (maxLength
    and minLength) made optional and nullable, the way Pydantic
    emits ``str | None = None``, also reported both limits
    unclassified on patch 397."""
    baseline, _baseline_api, head = _planted()
    card = _component(head, "Card")
    title = _properties(card)["title"]
    _properties(card)["title"] = {"anyOf": [title, {"type": "null"}]}
    required = card["required"]
    assert isinstance(required, list)
    required.remove("title")
    differences = classify(baseline, head, frozenset())
    assert {item.detail.rsplit(": ", 1)[-1] for item in differences} == {
        "became optional",
        "became nullable",
    }, [item.line() for item in differences]


def _throwaway_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, openapi: bytes) -> str:
    """A repo whose stable tag's ``engine/openapi.json`` holds ``openapi``.

    The gate reads its baseline from that repo instead of this one.
    The repo is made without the machine's git settings: a signing
    rule would ask for a key or an editor, a global hooks path would
    run the owner's hooks, and a ``GIT_DIR`` inherited from a hook
    would point ``add`` and ``commit`` at the real repository
    (task 472 review, finding 2).
    """
    repo = tmp_path / "repo"
    (repo / "engine").mkdir(parents=True)
    (repo / "engine" / "openapi.json").write_bytes(openapi)
    git = [
        "git",
        *("-c", "user.email=gate@example.invalid"),
        *("-c", "user.name=Gate"),
        *("-c", "commit.gpgSign=false"),
        *("-c", "tag.gpgSign=false"),
        *("-c", "core.hooksPath=/dev/null"),
    ]
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")} | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    for args in (
        ["init", "-q"],
        ["add", "."],
        ["commit", "-q", "-m", "baseline"],
        ["tag", "stable-20261213"],
    ):
        subprocess.run([*git, *args], cwd=repo, check=True, capture_output=True, env=env)
    monkeypatch.setattr(_b, "REPO", repo)
    return "stable-20261213"


def test_a_baseline_file_that_is_not_utf8_fails_naming_what_to_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 472 items 2 and 4: git output that is not UTF-8 becomes
    an assertion naming the stable tag names and files to check,
    not a UnicodeDecodeError stopping the run."""
    tag = _throwaway_repo(monkeypatch, tmp_path, b"\xff")
    with pytest.raises(AssertionError, match="not UTF-8") as raised:
        _ = _b.baseline(tag)
    assert "check the stable tag names and the files at the tag" in str(raised.value)


def test_a_baseline_file_that_is_not_a_json_object_fails_naming_the_next_step(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 472 items 2 and 4: JSON that is not an object is refused
    with the next step, not read as a schema."""
    tag = _throwaway_repo(monkeypatch, tmp_path, b"[1, 2]")
    with pytest.raises(AssertionError, match="is not a JSON object") as raised:
        _ = _b.baseline(tag)
    assert "fetch the tags (git fetch --tags) and check the tag" in str(raised.value)


def test_a_baseline_file_with_an_oversized_integer_fails_as_not_json(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 472 item 3: an integer past Python's digit limit raises
    ValueError inside json.loads, not JSONDecodeError; the baseline
    reports it with the not-JSON message instead of stopping pytest
    with an INTERNALERROR."""
    tag = _throwaway_repo(monkeypatch, tmp_path, b'{"x": ' + b"1" * 5000 + b"}")
    with pytest.raises(AssertionError, match="is not JSON"):
        _ = _b.baseline(tag)


def test_a_baseline_file_nested_too_deep_fails_as_not_json(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 472 item 3, the other half (review finding 4): a file
    nested too deep to parse raises RecursionError inside
    json.loads, which is not a ValueError; it is reported with the
    same not-JSON message."""
    tag = _throwaway_repo(monkeypatch, tmp_path, b"[" * 200_000)
    with pytest.raises(AssertionError, match="is not JSON") as raised:
        _ = _b.baseline(tag)
    assert isinstance(raised.value.__cause__, RecursionError)


def test_reply_to_addition_remains_breaking_without_advertised_capability() -> None:
    """Task 641: the message bodies refuse unknown fields, so an app may send
    ``reply_to`` only when the version answer advertises it."""
    planted, baseline_api, _ = _planted()
    parsed: JsonValue = json.loads((_b.REPO / "engine" / "openapi.json").read_text())
    head = _obj(parsed)
    _ = _properties(_component(head, "VersionOut")).pop("reply_to")
    failures = _gate_failures(planted, baseline_api, head, frozenset())
    for method in ("POST", "PUT"):
        assert any(
            method + " /v1/conversations" in issue and "reply_to" in issue for issue in failures
        )


def test_always_allow_site_addition_remains_breaking_without_advertised_capability() -> None:
    """Task 246: the decision body refuses unknown fields, so an app may send
    ``always_allow_site`` only when the version answer advertises it."""
    planted, baseline_api, _ = _planted()
    parsed: JsonValue = json.loads((_b.REPO / "engine" / "openapi.json").read_text())
    head = _obj(parsed)
    _ = _properties(_component(head, "VersionOut")).pop("always_allow_site")
    failures = _gate_failures(planted, baseline_api, head, frozenset())
    assert any(
        "/v1/approvals/{approval_id}/decision" in issue and "always_allow_site" in issue
        for issue in failures
    )


def test_schedule_create_id_remains_breaking_without_advertised_capability() -> None:
    """Task 761: the schedule create refuses unknown fields, so an app may
    send the intent ``id`` only when the version answer advertises it."""
    planted, baseline_api, _ = _planted()
    parsed: JsonValue = json.loads((_b.REPO / "engine" / "openapi.json").read_text())
    head = _obj(parsed)
    _ = _properties(_component(head, "VersionOut")).pop("schedule_create_id")
    failures = _gate_failures(planted, baseline_api, head, frozenset())
    assert any("POST /v1/schedules request.id" in issue for issue in failures)
