"""Live Activity hooks (task 617): notifier wiring over the real stores.

A recording sender stands in for APNs; the clock is fixed and the tick
sleep is gated by the test, so nothing here waits on real time.
"""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from maxd.approvals.types import Approval, ApprovalRequested, ApprovalResolved
from maxd.json_types import JsonObject
from maxd.notify.live_activity_delivery import LiveActivityDelivery
from maxd.notify.live_activity_wiring import LiveActivityWiring
from maxd.notify.notifier import PushNotifier
from maxd.providers.base import Error, TextDelta
from maxd.run_watchers import RunWatchers
from maxd.secret_requests.types import SecretRequest, SecretRequested
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, Run, RunStore
from maxd.store.conversation_delete import delete_conversation
from maxd.store.goals import ScheduleStore
from maxd.store.live_activity_tokens import LiveActivityTokenStore
from maxd.store.push_preferences import PushPreferenceStore
from support.push_fixture import DEVICE_A, RecordingSender, Sent, wait_sends
from support.push_fixture import alerts as visible_alerts

NOW = 1_000_000
START = "start-token"
UPDATE = "update-token"


@dataclass(slots=True)
class Harness:
    settings: Settings
    sender: RecordingSender
    notifier: PushNotifier
    runs: RunStore
    tokens: LiveActivityTokenStore
    device_id: int
    gate: asyncio.Event = field(default_factory=asyncio.Event)

    def new_run(self) -> Run:
        chat = ConversationStore(self.settings.database_path).create_conversation(None)
        return self.runs.create_run(chat.id)

    def activity(self) -> list[Sent]:
        return [s for s in self.sender.sent if s[2].push_type == "liveactivity"]

    def alerts(self) -> list[Sent]:
        """Visible alert pushes; background wake-ups (task 407) ride beside them."""
        return visible_alerts([s for s in self.sender.sent if s[2].push_type != "liveactivity"])

    def events(self) -> list[object]:
        return [cast(JsonObject, s[3]["aps"])["event"] for s in self.activity()]

    def phases(self) -> list[object]:
        aps = [cast(JsonObject, s[3]["aps"]) for s in self.activity()]
        return [cast(JsonObject, a["content-state"])["phase"] for a in aps]


def make(tmp_path: Path, *, wired: bool = True) -> Harness:
    settings = Settings(data_dir=tmp_path)
    devices = DeviceTokenStore(settings.database_path)
    devices.initialize()
    device_id = devices.device_id(devices.create_device_token("phone"))
    assert device_id is not None
    devices.set_push_token(device_id, DEVICE_A, "sandbox")
    tokens = LiveActivityTokenStore(settings.database_path)
    tokens.set_start_token(device_id, START, "sandbox")
    sender = RecordingSender("sent")
    runs = RunStore(settings.database_path)
    harness_gate = asyncio.Event()

    async def gated_sleep(_seconds: float) -> None:
        await harness_gate.wait()
        harness_gate.clear()

    wiring = (
        LiveActivityWiring(
            LiveActivityDelivery(sender, tokens, lambda: NOW),
            tokens,
            runs,
            lambda: NOW,
            sleep=gated_sleep,
        )
        if wired
        else None
    )
    notifier = PushNotifier(
        sender,
        devices,
        ScheduleStore(settings.database_path),
        600,
        RunWatchers(),
        PushPreferenceStore(settings.database_path),
        live_activity=wiring,
    )
    return Harness(settings, sender, notifier, runs, tokens, device_id, harness_gate)


def approval(run: Run) -> Approval:
    return Approval(
        "approval-1",
        run.id,
        "browser_act",
        "payment",
        "Pay",
        "pending",
        "2026-12-15T00:00:00+00:00",
        None,
        None,
        categories=("payment",),
        conversation_id=run.conversation_id,
    )


def test_chat_spawn_starts_activity_and_ineligible_spawns_send_nothing(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make(tmp_path)
        run = h.new_run()
        h.notifier.live_activity_spawned(run, "chat", True)
        await h.notifier.wait_idle()
        [sent] = h.activity()
        assert sent[0] == START and sent[2].priority == 10
        aps = cast(JsonObject, sent[3]["aps"])
        assert aps["event"] == "start"
        assert aps["attributes"] == {"runID": run.id, "conversationID": run.conversation_id}
        # Tidy and owner-invisible spawns neither send nor supersede.
        h.notifier.live_activity_spawned(h.new_run(), "tidy", True)
        h.notifier.live_activity_spawned(h.new_run(), "scheduled", False)
        await h.notifier.wait_idle()
        assert len(h.activity()) == 1 and h.alerts() == []
        await h.notifier.close()

    asyncio.run(scenario())


def test_approval_and_secret_ask_then_resolution_tick_returns_to_working(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make(tmp_path)
        run = h.new_run()
        h.notifier.live_activity_spawned(run, "chat", True)
        await h.notifier.wait_idle()
        h.tokens.set_activity_token(h.device_id, run.id, UPDATE, "sandbox")
        h.runs.append_event(run.id, TextDelta("Working on it"))
        h.runs.append_event(
            run.id, ApprovalRequested("approval-1", "payment", "Pay", categories=("payment",))
        )
        await h.notifier.approval_needed(approval(run))
        await h.notifier.wait_idle()
        assert h.events() == ["start", "update"] and h.phases()[-1] == "asking"
        assert h.activity()[-1][0] == UPDATE and len(h.alerts()) == 1
        # No resolution hook exists: the tick re-derives working.
        h.runs.append_event(run.id, ApprovalResolved("approval-1", "allowed"))
        h.gate.set()
        await wait_sends(h.sender, 5)  # start, asking, alert, background wake-up, working
        assert h.phases()[-1] == "working"
        h.runs.append_event(
            run.id, SecretRequested("secret-1", "Password", "Sign in", "example.com", "password")
        )
        await h.notifier.secret_needed(
            SecretRequest(
                "secret-1",
                run.id,
                "Password",
                "Sign in",
                "example.com",
                "password",
                "pending",
                None,
                "2026-12-15T00:00:00+00:00",
                None,
                None,
                conversation_id=run.conversation_id,
            )
        )
        await h.notifier.wait_idle()
        assert h.phases()[-1] == "asking"
        await h.notifier.close()

    asyncio.run(scenario())


def test_silent_run_ended_ends_activity_without_an_alert(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make(tmp_path)
        run = h.new_run()
        h.notifier.live_activity_spawned(run, "chat", True)
        await h.notifier.wait_idle()
        h.tokens.set_activity_token(h.device_id, run.id, UPDATE, "sandbox")
        error = Error("interrupted", "Stopped")
        assert h.runs.try_end_run(run.id, error)
        ended = h.runs.get_run(run.id)
        assert ended is not None
        await h.notifier.run_ended(ended, error, "", True)
        await h.notifier.wait_idle()
        assert h.events() == ["start", "end"] and h.phases()[-1] == "stopped"
        aps = cast(JsonObject, h.activity()[-1][3]["aps"])
        assert aps["dismissal-date"] == NOW + 900
        assert h.tokens.activity_rows() == [] and h.alerts() == []
        await h.notifier.close()

    asyncio.run(scenario())


def test_superseding_spawn_ends_the_old_activity_then_starts(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make(tmp_path)
        first = h.new_run()
        h.notifier.live_activity_spawned(first, "chat", True)
        await h.notifier.wait_idle()
        h.tokens.set_activity_token(h.device_id, first.id, UPDATE, "sandbox")
        h.notifier.live_activity_spawned(h.new_run(), "scheduled", True)
        await h.notifier.wait_idle()
        assert h.events() == ["start", "end", "start"]
        aps = cast(JsonObject, h.activity()[1][3]["aps"])
        assert aps["dismissal-date"] == NOW  # superseded: no linger
        assert h.tokens.activity_rows() == []
        await h.notifier.close()

    asyncio.run(scenario())


def test_pushes_off_notifier_behaves_as_before(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make(tmp_path, wired=False)
        run = h.new_run()
        h.notifier.live_activity_spawned(run, "chat", True)
        h.notifier.start_live_activity_sweep()
        await h.notifier.approval_needed(approval(run))
        error = Error("interrupted", "Stopped")
        assert h.runs.try_end_run(run.id, error)
        ended = h.runs.get_run(run.id)
        assert ended is not None
        await h.notifier.run_ended(ended, error, "", True)
        await h.notifier.wait_idle()
        assert h.activity() == [] and len(h.alerts()) == 1  # approval only
        await h.notifier.close()

    asyncio.run(scenario())


def test_desktop_blocked_pokes_the_activity(tmp_path: Path) -> None:
    async def scenario() -> None:
        h = make(tmp_path)
        run = h.new_run()
        h.notifier.live_activity_spawned(run, "chat", True)
        await h.notifier.wait_idle()
        h.tokens.set_activity_token(h.device_id, run.id, UPDATE, "sandbox")
        h.runs.append_event(run.id, TextDelta("Working on it"))
        await h.notifier.desktop_blocked(run, "Desktop is locked", True)
        await h.notifier.wait_idle()
        assert h.events() == ["start", "update"] and h.phases()[-1] == "working"
        assert len(h.alerts()) == 1
        await h.notifier.close()

    asyncio.run(scenario())


def test_conversation_delete_removes_activity_rows(tmp_path: Path) -> None:
    h = make(tmp_path)
    run = h.new_run()
    h.tokens.set_activity_token(h.device_id, run.id, UPDATE, "sandbox")
    assert h.runs.try_end_run(run.id, Error("interrupted", "Stopped"))
    result = delete_conversation(
        h.settings.database_path, tmp_path / "attachments", run.require_conversation_id()
    )
    assert result == "deleted" and h.tokens.activity_rows() == []
