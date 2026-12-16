"""Pushes for a scheduled run that waits for an approval."""

import asyncio
from pathlib import Path
from typing import cast

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.api.run_launch import RUN_LIMITS, RunLauncher, RunToolAccess
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.json_types import JsonObject
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.notify.notifier import PushNotifier
from maxd.notify.sender import PushOptions
from maxd.run_watchers import RunWatchers
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.policy import PolicyStore
from maxd.store.push_preferences import PushPreferenceStore
from support.push_fixture import (
    APPROVAL_SECONDS,
    DEVICE_A,
    DEVICE_B,
    DUE,
    MCP_URL,
    NOW,
    PROMPT,
    AskingProvider,
    RecordingSender,
    alert,
    alerts,
    desktop_ready,
    last_run_id,
    wait_finished,
    wait_sends,
)


def test_a_scheduled_run_waiting_for_approval_pushes_once(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        devices = DeviceTokenStore(settings.database_path)
        devices.initialize()
        phone = devices.device_id(devices.create_device_token("fixture phone"))
        assert phone is not None
        devices.set_push_token(phone, DEVICE_A, "sandbox")
        tablet = devices.device_id(devices.create_device_token("fixture tablet"))
        assert tablet is not None
        devices.set_push_token(tablet, DEVICE_B, "production")
        schedules = ScheduleStore(settings.database_path)
        sender = RecordingSender("sent")
        notifier = PushNotifier(
            sender,
            devices,
            schedules,
            APPROVAL_SECONDS,
            RunWatchers(),
            PushPreferenceStore(settings.database_path),
        )
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
        broker.notify = notifier
        run_tokens = RunTokens()
        launcher = RunLauncher(
            settings,
            AskingProvider(
                ApprovalGate(broker, run_tokens, PolicyStore(settings.database_path)), run_tokens
            ),
            desktop_ready,
            RunToolAccess(MCP_URL, run_tokens),
            broker,
            RUN_LIMITS,
            lambda: DUE,
            None,
            disabled_keep_awake(),
        )
        schedule = schedules.create(
            ScheduleSpec(prompt=PROMPT, kind="once", run_at=DUE, approval_mode="ask_risky"), NOW
        )
        launcher.scheduled(DueSlot(schedule, DUE))
        run_id = last_run_id(settings)

        await wait_sends(sender, 4)  # alert + wake-up, two devices
        await notifier.wait_idle()
        assert [(token, environment) for token, environment, _, _ in alerts(sender.sent)] == [
            (DEVICE_A, "sandbox"),
            (DEVICE_B, "production"),
        ]
        [_, _, options, payload] = alerts(sender.sent)[0]
        aps = cast(JsonObject, payload["aps"])
        assert aps["category"] == "APPROVAL"
        assert "Send reply" in str(alert(payload)["body"])
        [pending] = ApprovalStore(settings.database_path).list(["pending"], 1)
        assert payload["approval_id"] == pending.id
        assert payload["kind"] == "approval"
        assert payload["summary"] == alert(payload)["body"]
        assert options.collapse_id == pending.id
        assert options.expiration is not None

        assert broker.decide(pending.id, True, phone, None) is not None
        await wait_finished(settings, run_id)
        await wait_sends(sender, 8)
        await notifier.wait_idle()
        assert [token for token, _, _, _ in alerts(sender.sent)[2:]] == [DEVICE_A, DEVICE_B]
        assert alert(alerts(sender.sent)[2][3])["title"] == PROMPT
        assert alerts(sender.sent)[2][3]["kind"] == "run_finished"
        assert alerts(sender.sent)[2][2] == PushOptions(None, None)

    asyncio.run(scenario())
