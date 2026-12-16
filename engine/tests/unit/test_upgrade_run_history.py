"""Upgrade smoke did not detect changed run fields or lost steps (task 400)."""

import sys
from pathlib import Path
from typing import cast

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import upgrade_checks
from upgrade_json import JsonObject
from upgrade_runs import replay_rows


@pytest.mark.parametrize(
    ("section", "key", "original", "changed"),
    [
        ("runs", "provider", "scripted", "other"),
        ("runs", "approval_mode", "ask_risky", "full_auto"),
        (
            "events",
            "data",
            {"type": "tool_result", "is_error": False},
            {"type": "tool_result", "is_error": 0},
        ),
        ("replay", "event", {"type": "done"}, {"type": "error"}),
        ("activity", "state", "finished", "failed"),
    ],
)
def test_mutated_run_history_names_the_field(
    section: str, key: str, original: object, changed: object
) -> None:
    before = {section: [cast(JsonObject, {"id": 7, key: original})]}
    after = {section: [cast(JsonObject, {"id": 7, key: changed})]}
    checks = upgrade_checks.run_history_checks(before, after)
    assert any(not item.ok and f"id 7: field {key}" in item.detail for item in checks)
    assert all(item.ok for item in upgrade_checks.run_history_checks(before, before))


def test_event_replay_keeps_the_wire_ids_and_ignores_heartbeats() -> None:
    """A replay must read real SSE frames, including a chunked data field and comments."""
    assert replay_rows(
        "run",
        [
            b": ping\r\n",
            b"\r\n",
            b"id: 5\r\n",
            b'data: {"type":"tool_call",\r\n',
            b'data: "name":"web_search"}\r\n',
            b"\r\n",
            b"id: 9\n",
            b'data: {"type":"done"}\n',
            b"\n",
        ],
    ) == [
        {"id": 5, "run_id": "run", "event": {"type": "tool_call", "name": "web_search"}},
        {"id": 9, "run_id": "run", "event": {"type": "done"}},
    ]


def test_a_truncated_event_replay_cannot_pass_as_a_complete_snapshot() -> None:
    """Only seeing the beginning of a run must fail, even if both captures ended early."""
    with pytest.raises(RuntimeError, match="without a terminal event"):
        replay_rows("run", [b"id: 5\n", b'data: {"type":"tool_call"}\n', b"\n"])
