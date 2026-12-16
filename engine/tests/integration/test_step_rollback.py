"""Real rollback fixture: no migration, so the newer engine's SQLite rows remain."""

import json
from contextlib import closing
from pathlib import Path

import pytest

from maxd.json_types import JsonObject
from maxd.providers.base import Done, TextDelta, ToolCall
from maxd.providers.events import event_from_dict, event_to_dict
from maxd.recovery import INTERRUPTED_MESSAGE
from maxd.settings import Settings
from maxd.store import RunStore, connect
from maxd.store.conversations import ConversationStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.tool_steps import ToolStepEvent
from support.attachments_api import client_for
from support.run_resume import TurnProvider, wait_for


def _future_run(settings: Settings, *, outcome: str, reason: str) -> str:
    path = settings.database_path
    chat = ConversationStore(path).create_conversation(None)
    request = MessageRun(chat.id, "Find the report", settings.provider, "full_auto", None)
    run = enqueue(path, request)
    assert run is not None
    store = RunStore(path)
    store.append_event(run.id, ToolCall("1", "browser_look"))
    step = ToolStepEvent(
        "1", "page_read", "browser_look", None, "failed", "tool_error", run.created_at, 21
    )
    event_id = store.append_event(run.id, step)
    store.interrupt_run(run.id, INTERRUPTED_MESSAGE)
    with closing(connect(path)) as db, db:
        db.execute(
            "UPDATE run_events SET data = json_set(data, '$.error_code', 'future_disconnect',"
            " '$.outcome', ?, '$.reason', ?) WHERE id = ?",
            (outcome, reason, event_id),
        )
    return run.id


@pytest.mark.parametrize(
    ("outcome", "reason", "expected"),
    [
        ("failed", "tool_error", ("failed", "tool_error")),
        ("denied", "future_reason", ("denied", None)),
        ("future_outcome", "future_reason", ("unknown", None)),
    ],
)
def test_steps_and_stream_after_rollback(
    tmp_path: Path, outcome: str, reason: str, expected: tuple[str, str | None]
) -> None:
    """Task 885, review of PR 1024: a new diagnostic code broke the steps timeline."""
    settings = Settings(data_dir=tmp_path)
    run_id = _future_run(settings, outcome=outcome, reason=reason)
    store = RunStore(settings.database_path)
    before = store.list_events(run_id, 0)
    assert before[1].data["error_code"] == "future_disconnect"
    with client_for(settings, TurnProvider([])) as client:
        response = client.get(f"/v1/runs/{run_id}/steps")
        assert response.status_code == 200
        [step] = response.json()["groups"][0]["steps"]
        assert (step["call_id"], step["kind"], step["duration_ms"]) == ("1", "page_read", 21)
        assert (step["outcome"], step["reason"]) == expected
        stream = client.get(f"/v1/runs/{run_id}/events")
        assert stream.status_code == 200
        frames = [json.loads(s[6:]) for s in stream.text.splitlines() if s.startswith("data: ")]
        assert [f["type"] for f in frames] == ["tool_call", "tool_step", "error"]
        assert (frames[1]["outcome"], frames[1]["reason"]) == expected
        assert "future_" not in stream.text + response.text
    assert store.list_events(run_id, 0) == before


def test_resume_after_rollback(tmp_path: Path) -> None:
    """Task 885, review of PR 1024: decoding the same row also broke manual Resume."""
    settings = Settings(data_dir=tmp_path)
    run_id = _future_run(settings, outcome="failed", reason="tool_error")
    provider = TurnProvider([[TextDelta("Found it."), Done()]])
    with client_for(settings, provider) as client:
        resumed = client.post(f"/v1/runs/{run_id}/resume")
        assert resumed.status_code == 201
        new_id = str(resumed.json()["run_id"])
        assert new_id != run_id
        store = RunStore(settings.database_path)
        wait_for(lambda: "done" in store.event_types(new_id), "resumed turn")
        [(_, system)] = provider.calls
        assert "Cut off during: browser_look" in system
        assert "future_disconnect" not in system
        assert client.post(f"/v1/runs/{run_id}/resume").status_code == 409


@pytest.mark.parametrize("archive", ["kind", "refusal"])
def test_archived_unknown_diagnostic_keeps_the_row_and_does_not_grant_permission(
    tmp_path: Path, archive: str
) -> None:
    """A new kind or refusal code must not break old-engine replay (task 885)."""
    settings = Settings(data_dir=tmp_path)
    run_id = _future_run(settings, outcome="denied", reason="tool_error")
    store = RunStore(settings.database_path)
    call, step, terminal = store.list_events(run_id, 0)
    changed: JsonObject = (
        {**step.data, "kind": "future_kind"}
        if archive == "kind"
        else {
            "type": "step_refused",
            "tool": "browser_look",
            "reason": "future_rule",
            "categories": ["web_browsing", "future_category"],
            "title_key": "generic",
            "title_args": {},
        }
    )
    with closing(connect(settings.database_path)) as db, db:
        db.execute(
            "UPDATE run_events SET type = ?, data = ? WHERE id = ?",
            (changed["type"], json.dumps(changed), step.id),
        )
    provider = TurnProvider([[TextDelta("Found it."), Done()]])
    with client_for(settings, provider) as client:
        if archive == "kind":
            timeline = client.get(f"/v1/runs/{run_id}/steps")
            [row] = timeline.json()["groups"][0]["steps"]
            assert (row["kind"], row["outcome"]) == ("unknown", "denied")
        else:
            activity = client.get("/v1/activity", params={"limit": 10})
            row = next(r for r in activity.json() if r["id"] == run_id)["refusal"]
            assert row is not None and row["reason"] == "unknown"
        response = client.get(f"/v1/runs/{run_id}/events")
        frames = [json.loads(s[6:]) for s in response.text.splitlines() if s.startswith("data: ")]
        ids = [int(s[4:]) for s in response.text.splitlines() if s.startswith("id: ")]
        assert ids == [call.id, step.id, terminal.id]
        assert [f["type"] for f in frames] == ["tool_call", changed["type"], "error"]
        if archive == "kind":
            assert frames[1]["kind"] == "unknown" and frames[1]["outcome"] == "denied"
        else:
            assert frames[1]["reason"] == "unknown"
            assert frames[1]["categories"] == ["web_browsing", "unknown"]
        assert "future_" not in response.text
        assert client.get("/v1/approvals").json() == []
        resumed = client.post(f"/v1/runs/{run_id}/resume")
        assert resumed.status_code == 201
        new_id = str(resumed.json()["run_id"])
        wait_for(lambda: "done" in store.event_types(new_id), "resumed turn")
        assert len(provider.calls) == 1
        assert "future_" not in provider.calls[0][1]
    assert store.list_events(run_id, 0)[1].data == changed
    roundtrip = event_to_dict(event_from_dict(changed))
    for field in ("kind", "reason", "categories"):
        assert roundtrip.get(field) == changed.get(field)
