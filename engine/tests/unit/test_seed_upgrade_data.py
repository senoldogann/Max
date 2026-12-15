"""Unit tests: the upgrade seed plan (task 364); the live seed/verify
cycle runs in apps/scripts/upgrade-smoke.sh on a Mac."""

import copy
import importlib.util
import json
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

#: The JSON the stand-in client answers with; the scripts' own type lives in a module this
#: file loads by path, so it cannot be imported here.
type _Json = bool | int | float | str | list[_Json] | dict[str, _Json] | None


def _load(name: str) -> ModuleType:
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location(name, scripts / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


upgrade_checks = _load("upgrade_checks")
upgrade_client = _load("upgrade_client")
upgrade_data = _load("upgrade_data")
upgrade_manifest = _load("upgrade_manifest")

# The scripts are on sys.path after _load, and basedpyright's extraPaths
# names them, so the helpers below type against the real Manifest.
from upgrade_manifest import Conversation, Manifest, Policy  # noqa: E402


def test_the_old_script_covers_every_seeded_run() -> None:
    turns = upgrade_data.provider_script("old")["turns"]
    # Long and short conversations, two approvals, a failure, a stop,
    # and the manual ideas refresh last.
    assert len(turns) == upgrade_data.LONG_TURNS + upgrade_data.SHORT_TURNS + 5
    seeded = json.loads(turns[-1][0]["text"])
    assert [idea["kind"] for idea in seeded] == ["chat", "chat", "schedule"]
    assert seeded[2]["cron"] != sys.modules["upgrade_ideas"].STARTER_IDEA_CRON
    kinds = [step["type"] for turn in turns for step in turn]
    assert kinds.count("approval") == 2
    assert kinds.count("error") == 1
    assert kinds.count("wait") == 1
    # The approval label must classify as a send, or the gate never asks.
    labels = [step["label"] for turn in turns for step in turn if step["type"] == "approval"]
    assert labels == ["Send reply", "Send reply"]


def test_the_new_script_is_the_one_chat_round() -> None:
    assert upgrade_data.provider_script("new") == {
        "turns": [[{"type": "text", "text": upgrade_data.CHAT_REPLY}]]
    }


def _seed_conversation() -> Conversation:
    return Conversation(
        row={
            "id": "conv-1",
            "title": "Seed approvals",
            "title_kind": "manual",
            "approval_mode": "ask_risky",
            "created_at": "2026-01-01T00:00:00Z",
        },
        messages=[
            {
                "id": "msg-1",
                "role": "user",
                "text": "hi",
                "created_at": "2026-01-01T00:00:01Z",
                "run_state": None,
                "failure": None,
            },
            {
                "id": "msg-2",
                "role": "assistant",
                "text": "hello",
                "created_at": "2026-01-01T00:00:02Z",
                "run_state": "done",
                "failure": {"code": "transient", "detail": {"kind": "provider"}},
            },
        ],
    )


def _seed_report_row() -> dict[str, _Json]:
    # Every problem_reports column, as report_state now reads them all.
    return {
        "id": upgrade_data.REPORT_ID,
        "platform": "macos",
        "body_sha256": "d" * 64,
        "body_json": "{}",
        "device_id": 1,
        "engine_version": "seed",
        "status": "open",
        "closed_by": None,
        "closed_at": None,
        "received_at": "2026-01-01T00:00:00Z",
        "screenshot_bytes": 8,
        "has_screenshot": 1,
    }


def _manifest() -> Manifest:
    return Manifest(
        engine_version={"api_version": 3, "engine_build": "seed-build"},
        conversations=[_seed_conversation()],
        approvals=[
            {
                "id": "appr-1",
                "status": "allowed",
                "summary": "Send reply",
                "tool": "send",
                "categories": ["web_browsing"],
                "decided_at": "2026-01-01T00:01:00Z",
                "decided_by_device": 1,
                "decided_credential_kind": None,
                "created_at": "2026-01-01T00:00:30Z",
                "details": {"host": "mail.example"},
            }
        ],
        policy=Policy(
            revision=2,
            choices={"web_browsing": "ask", "payment": "block", "desktop_control": "inherit"},
        ),
        goals=[{"id": "goal-1", "title": "Seed goal", "status": "active"}],
        ideas=[{"id": "idea-1", "title": "Seed idea", "kind": "schedule"}],
        schedules=[
            {"id": "sched-1", "prompt": "Seed yearly.", "enabled": True, "approval_mode": "ask"},
            {"id": "sched-2", "prompt": "Seed off.", "enabled": False, "approval_mode": "ask"},
        ],
        devices=[
            {
                "id": 1,
                "name": "Mac",
                "kind": "mac",
                "created_at": "2026-01-01T00:00:00Z",
                "proof_key": None,
            }
        ],
        settings_file={"opencode_go_model": "seed-model"},
        settings_problem=None,
        memory_sha256={"soul": "a" * 64, "memory": "b" * 64},
        report_body={"id": upgrade_data.REPORT_ID},
        report_row=_seed_report_row(),
        report_screenshot_sha256="e" * 64,
        skips=list(upgrade_manifest.SKIPS),
        run_history={"runs": [], "events": [], "replay": [], "activity": []},
    )


def _failure_names(before: Manifest, now: Manifest) -> set[str]:
    return {check.name for check in upgrade_checks.manifest_checks(before, now) if not check.ok}


def test_an_unchanged_manifest_passes_every_check() -> None:
    assert _failure_names(_manifest(), _manifest()) == set()


def test_mutating_any_manifest_field_fails_its_check() -> None:
    """Found by the task 364 review: the old checks hashed picked fields,
    so a migration that rewrote approval_mode, titles, approval details,
    schedule fields or device created_at passed every check. The
    branch cases (re-check N6) each turn one comparison off in spirit:
    a removed field, the policy revision, settings_problem, message
    order, a non-explicit policy choice, the schedule on/off pair."""
    mutations: dict[str, Callable[[Manifest], Manifest]] = {
        "conversations unchanged": lambda m: _mutated(
            m, lambda n: n.conversations[0].row.update(title="Retitled")
        ),
        "messages unchanged": lambda m: _mutated(
            m,
            lambda n: n.conversations[0].messages[1].update(created_at="2026-01-02T00:00:00Z"),
        ),
        "approvals unchanged": lambda m: _mutated(m, lambda n: n.approvals[0].update(summary=None)),
        "explicit Ask/Block choices unchanged": lambda m: _mutated(
            m, lambda n: n.policy.choices.update(web_browsing="allow")
        ),
        "goals unchanged": lambda m: _mutated(m, lambda n: n.goals[0].update(status="done")),
        "ideas unchanged": lambda m: _mutated(m, lambda n: n.ideas[0].update(title="Other")),
        "schedules unchanged, one switched off": lambda m: _mutated(
            m, lambda n: n.schedules[0].update(approval_mode="full_auto")
        ),
        "devices unchanged": lambda m: _mutated(
            m, lambda n: n.devices[0].update(created_at="2026-01-02T00:00:00Z")
        ),
        "settings.json values unchanged": lambda m: _mutated(
            m, lambda n: n.settings_file.update(opencode_go_model="other")
        ),
        "memory files unchanged": lambda m: _mutated(
            m, lambda n: n.memory_sha256.update(soul="c" * 64)
        ),
        # Branch cases: each fails only through the named comparison.
        "devices unchanged (field gone)": lambda m: _mutated(
            m, lambda n: n.devices[0].pop("proof_key")
        ),
        "explicit Ask/Block choices unchanged (revision)": lambda m: replace(
            m, policy=Policy(revision=3, choices=dict(m.policy.choices))
        ),
        "settings.json values unchanged (problem)": lambda m: replace(
            m, settings_problem="is not valid JSON"
        ),
        "messages unchanged (order)": lambda m: _mutated(
            m, lambda n: n.conversations[0].messages.reverse()
        ),
        "explicit Ask/Block choices unchanged (other choice)": lambda m: _mutated(
            m, lambda n: n.policy.choices.update(desktop_control="allow")
        ),
    }
    for label, mutate in mutations.items():
        expected = label.split(" (")[0]
        assert _failure_names(_manifest(), mutate(_manifest())) == {expected}, label
    # The schedule on/off pair alone: identical rows, both switched on
    # in the seeded manifest itself, so only the pair check can fail.
    both_on = _mutated(_manifest(), lambda n: n.schedules[1].update(enabled=True))
    assert _failure_names(both_on, copy.deepcopy(both_on)) == {
        "schedules unchanged, one switched off"
    }


def _mutated(manifest: Manifest, change: Callable[[Manifest], object]) -> Manifest:
    now = copy.deepcopy(manifest)
    change(now)
    return now


def test_a_lost_or_added_conversation_fails_the_conversations_check() -> None:
    lost = _mutated(_manifest(), lambda n: n.conversations.clear())
    assert _failure_names(_manifest(), lost) == {"conversations unchanged"}
    added = copy.deepcopy(_manifest())
    added.conversations.append(copy.deepcopy(added.conversations[0]))
    added.conversations[1].row["id"] = "conv-2"
    assert _failure_names(_manifest(), added) == {"conversations unchanged"}


def test_a_field_the_new_engine_adds_is_reported_not_failed() -> None:
    now = copy.deepcopy(_manifest())
    now.goals[0]["new_field"] = True
    now.approvals[0]["details"] = {"host": "mail.example", "new_nested": 1}
    checks = upgrade_checks.manifest_checks(_manifest(), now)
    assert [check.name for check in checks if not check.ok] == []
    assert any("new field goals.new_field" in check.name for check in checks)
    assert any("new field approvals.details.new_nested" in check.name for check in checks)


def test_a_type_change_is_a_change_even_when_python_equality_passes() -> None:
    """The bug (task 364 re-check N3): row comparison used Python ==, so
    enabled: 1 for true and 2.0 for 2 passed, which the Swift decoder
    rejects."""
    now = copy.deepcopy(_manifest())
    now.schedules[0]["enabled"] = 1
    now.approvals[0]["decided_by_device"] = 1.0
    checks = upgrade_checks.manifest_checks(_manifest(), now)
    details = [check.detail for check in checks if not check.ok]
    assert any("field enabled changed True -> 1" in detail for detail in details), details
    assert any("field decided_by_device changed 1 -> 1.0" in detail for detail in details), details


def test_every_problem_is_its_own_line() -> None:
    """The bug (task 364 re-check N4): problems were capped at five, so
    the approval_mode change that mattered most was not named."""
    now = copy.deepcopy(_manifest())
    for index in range(7):
        now.conversations[0].row[f"field_{index}"] = index
    before = copy.deepcopy(now)
    for index in range(7):
        now.conversations[0].row[f"field_{index}"] = index + 100
    checks = upgrade_checks.manifest_checks(before, now)
    failures = [check for check in checks if not check.ok]
    assert len(failures) == 7
    assert all("field_" in check.detail for check in failures)


def test_the_report_row_and_screenshot_are_compared() -> None:
    """The bug (task 364 re-check N1): the re-PUT answers from the body
    hash alone and rewrites a lost screenshot, so a migration closing
    the report or dropping the file passed."""
    before = _manifest()
    assert before.report_row is not None
    closed = dict(before.report_row, status="closed")
    checks = upgrade_checks.report_checks(before, closed, before.report_screenshot_sha256)
    assert [check.detail for check in checks if not check.ok] == ["status: 'open' -> 'closed'"]
    checks = upgrade_checks.report_checks(before, before.report_row, "f" * 64)
    assert any("screenshot sha256" in check.detail for check in checks if not check.ok)
    checks = upgrade_checks.report_checks(
        before, before.report_row, before.report_screenshot_sha256
    )
    assert all(check.ok for check in checks)
    # Round 4 (Run D): row changed and file gone; both named.
    rewritten = dict(before.report_row, body_json='{"x": 1}')
    checks = upgrade_checks.report_checks(before, rewritten, None)
    details = [check.detail for check in checks if not check.ok]
    assert any(detail.startswith("body_json:") for detail in details), details
    assert any("screenshot sha256" in detail and detail.endswith("-> None") for detail in details)
    assert not any("holds no report row" in detail for detail in details)
    # has_screenshot True is not 1: the row comparison is type-strict.
    typed = dict(before.report_row, has_screenshot=True)
    checks = upgrade_checks.report_checks(before, typed, before.report_screenshot_sha256)
    assert [check.detail for check in checks if not check.ok] == ["has_screenshot: 1 -> True"]
    # A column only the new engine stores is a new field, not a failure.
    grown = dict(before.report_row, new_column="x")
    checks = upgrade_checks.report_checks(before, grown, before.report_screenshot_sha256)
    assert all(check.ok for check in checks)
    assert any("new field problem_reports.new_column" in check.name for check in checks)
    # Round 5: missing row hides no changed screenshot; a column only
    # OLD had is named gone. Both branches survived mutation before.
    checks = upgrade_checks.report_checks(before, None, "f" * 64)
    details = [check.detail for check in checks if not check.ok]
    assert any("holds no report row" in detail for detail in details), details
    assert any("screenshot sha256" in detail for detail in details), details
    shrunk = {key: value for key, value in before.report_row.items() if key != "status"}
    checks = upgrade_checks.report_checks(before, shrunk, before.report_screenshot_sha256)
    assert [check.detail for check in checks if not check.ok] == ["status: 'open' -> gone"]


def test_a_new_policy_category_must_inherit() -> None:
    now = copy.deepcopy(_manifest())
    now.policy.choices["run_commands"] = "inherit"
    checks = upgrade_checks.manifest_checks(_manifest(), now)
    assert [check.name for check in checks if not check.ok] == []
    assert any(check.name == "new category run_commands (inherit)" for check in checks)
    now.policy.choices["run_commands"] = "allow"
    assert _failure_names(_manifest(), now) == {"new category run_commands (inherit)"}


def test_only_the_new_engines_starter_idea_may_appear() -> None:
    """Found on the Mac (task 364 round 3): the new engine offers its
    morning summary starter at start and the stable build has none, so
    "ideas unchanged" turned a clean upgrade red."""
    starter: dict[str, _Json] = {
        "id": "idea-starter",
        "title": "Sabah özeti",
        "kind": "schedule",
        "cron": sys.modules["upgrade_ideas"].STARTER_IDEA_CRON,
    }
    offered = copy.deepcopy(_manifest())
    offered.ideas.append(starter)
    checks = upgrade_checks.manifest_checks(_manifest(), offered)
    assert [check.name for check in checks if not check.ok] == []
    assert [check.name for check in checks].count(upgrade_checks.STARTER_IDEA_CHECK) == 1
    other = copy.deepcopy(offered)
    other.ideas.append({"id": "idea-other", "title": "Other", "kind": "chat", "cron": None})
    assert _failure_names(_manifest(), other) == {"ideas unchanged"}
    # A schedule idea in another slot is not the starter: without the
    # cron condition this would pass as the starter (round 4).
    wrong_slot = copy.deepcopy(_manifest())
    wrong_slot.ideas.append(dict(starter, id="idea-wrong-slot", cron="15 18 * * 5"))
    assert _failure_names(_manifest(), wrong_slot) == {"ideas unchanged"}
    twice = copy.deepcopy(offered)
    twice.ideas.append(dict(starter, id="idea-starter-2"))
    assert _failure_names(_manifest(), twice) == {"ideas unchanged"}
    # The old engine already offered the starter (stable-20261212), so it
    # is seeded data: unchanged it passes with no "new idea" line, and a
    # starter the new engine adds beside it is the second one.
    kept = upgrade_checks.manifest_checks(offered, copy.deepcopy(offered))
    assert [check.name for check in kept if not check.ok] == []
    assert upgrade_checks.STARTER_IDEA_CHECK not in [check.name for check in kept]
    assert _failure_names(offered, twice) == {"ideas unchanged"}


def test_the_manifest_round_trips_and_refuses_an_unknown_version() -> None:
    manifest = _manifest()
    restored = upgrade_manifest.manifest_from_json(upgrade_manifest.manifest_to_json(manifest))
    assert restored == manifest
    raw = upgrade_manifest.manifest_to_json(manifest)
    raw["manifest_version"] = 99
    with pytest.raises(ValueError, match="manifest version 99"):
        upgrade_manifest.manifest_from_json(raw)


def test_a_malformed_exchange_reply_never_prints_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Found by the task 364 review: shape errors previewed the whole
    reply object, token included."""
    secret = "paired-token-secret-value"

    def exchange(client: SimpleNamespace, body: dict[str, _Json]) -> dict[str, _Json]:
        return {"token": secret, "device_id": "not-an-integer"}

    def post(path: str, body: dict[str, _Json]) -> dict[str, _Json]:
        return {"code": "123456"}

    monkeypatch.setattr(upgrade_data, "http_exchange", exchange)
    client = SimpleNamespace(post=post)
    # The class upgrade_data itself raises, not this file's second load.
    shape_error = sys.modules["upgrade_json"].JsonShapeError
    with pytest.raises(shape_error) as caught:
        upgrade_data.pair_device(client)
    assert secret not in str(caught.value)
