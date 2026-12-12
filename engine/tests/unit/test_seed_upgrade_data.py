"""Unit tests: the upgrade seed plan (task 364).

The seed script runs against the old build through the public API, so
its provider script and manifest checks are plain data here; the live
seed/verify cycle runs in apps/scripts/upgrade-smoke.sh on a Mac.
"""

import copy
import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest


def _load(name: str) -> ModuleType:
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location(name, scripts / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


upgrade_client = _load("upgrade_client")
upgrade_data = _load("upgrade_data")
upgrade_manifest = _load("upgrade_manifest")
seed_upgrade_data = _load("seed_upgrade_data")


def test_the_old_script_covers_every_seeded_run() -> None:
    turns = upgrade_data.provider_script("old")["turns"]
    # Long and short conversations, two approvals, a failure, a stop.
    assert len(turns) == upgrade_data.LONG_TURNS + upgrade_data.SHORT_TURNS + 4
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


def _manifest() -> Any:
    conversation = upgrade_manifest.Conversation
    policy = upgrade_manifest.Policy
    return upgrade_manifest.Manifest(
        engine_version={"api_version": 3, "engine_build": "seed-build"},
        conversations=[
            conversation(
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
                        "failure": None,
                    },
                ],
            )
        ],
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
            }
        ],
        policy=policy(revision=2, choices={"web_browsing": "ask", "payment": "block"}),
        goals=[{"id": "goal-1", "title": "Seed goal", "status": "active"}],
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
        skips=list(upgrade_data.SKIPS),
    )


def _failures(before: Any, now: Any) -> list[str]:
    return [check.name for check in seed_upgrade_data.manifest_checks(before, now) if not check.ok]


def test_an_unchanged_manifest_passes_every_check() -> None:
    assert _failures(_manifest(), _manifest()) == []


def test_mutating_any_manifest_field_fails_exactly_one_check() -> None:
    """Found by the task 364 review: the old checks hashed picked fields,
    so a migration that rewrote approval_mode, titles, approval details,
    schedule fields or device created_at passed every check."""
    mutations: dict[str, Callable[[Any], None]] = {
        "conversations unchanged": lambda m: m.conversations[0].row.update(title="Retitled"),
        "messages unchanged": lambda m: (
            m.conversations[0].messages[1].update(created_at="2026-01-02T00:00:00Z")
        ),
        "approvals unchanged": lambda m: m.approvals[0].update(summary=None),
        "explicit Ask/Block choices unchanged": lambda m: m.policy.choices.update(
            web_browsing="allow"
        ),
        "goals unchanged": lambda m: m.goals[0].update(status="done"),
        "schedules unchanged": lambda m: m.schedules[0].update(approval_mode="full_auto"),
        "devices unchanged": lambda m: m.devices[0].update(created_at="2026-01-02T00:00:00Z"),
        "settings.json values unchanged": lambda m: m.settings_file.update(
            opencode_go_model="other"
        ),
        "memory files unchanged": lambda m: m.memory_sha256.update(soul="c" * 64),
    }
    for expected, mutate in mutations.items():
        now = copy.deepcopy(_manifest())
        mutate(now)
        assert _failures(_manifest(), now) == [expected], expected


def test_a_lost_or_added_conversation_fails_the_conversations_check() -> None:
    lost = copy.deepcopy(_manifest())
    lost.conversations.clear()
    assert _failures(_manifest(), lost) == ["conversations unchanged"]
    added = copy.deepcopy(_manifest())
    added.conversations.append(copy.deepcopy(added.conversations[0]))
    added.conversations[1].row["id"] = "conv-2"
    assert _failures(_manifest(), added) == ["conversations unchanged"]


def test_a_field_the_new_engine_adds_is_reported_not_failed() -> None:
    now = copy.deepcopy(_manifest())
    now.goals[0]["new_field"] = True
    checks = seed_upgrade_data.manifest_checks(_manifest(), now)
    assert [check.name for check in checks if not check.ok] == []
    assert any("new field goals.new_field" in check.name for check in checks)


def test_a_new_policy_category_must_inherit() -> None:
    now = copy.deepcopy(_manifest())
    now.policy.choices["run_commands"] = "inherit"
    checks = seed_upgrade_data.manifest_checks(_manifest(), now)
    assert [check.name for check in checks if not check.ok] == []
    assert any(check.name == "new category run_commands (inherit)" for check in checks)
    now.policy.choices["run_commands"] = "allow"
    assert _failures(_manifest(), now) == ["new category run_commands (inherit)"]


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

    def exchange(client: Any, body: Any) -> dict[str, Any]:
        return {"token": secret, "device_id": "not-an-integer"}

    def post(path: str, body: Any) -> dict[str, Any]:
        return {"code": "123456"}

    monkeypatch.setattr(upgrade_data, "http_exchange", exchange)
    client = SimpleNamespace(post=post)
    # The class upgrade_data itself raises, not this file's second load.
    shape_error = sys.modules["upgrade_json"].JsonShapeError
    with pytest.raises(shape_error) as caught:
        upgrade_data.pair_device(client)
    assert secret not in str(caught.value)


def test_the_build_match_rule_is_the_apps() -> None:
    matches = upgrade_client.build_matches
    assert matches({"engine_build": "abc", "engine_version": "1.0"}, "abc")
    assert not matches({"engine_build": "abc", "engine_version": "1.0"}, "1.0")
    assert matches({"engine_build": None, "engine_version": "1.0"}, "1.0")
    assert not matches({"engine_version": "1.0"}, "abc")
