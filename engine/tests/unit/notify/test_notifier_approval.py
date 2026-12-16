"""PushNotifier.approval_needed carries the approval's own categories into the push."""

import asyncio
from pathlib import Path
from typing import cast

import pytest

from maxd.approvals.types import CATEGORIES_KNOWN_TO_SUPPORTED_APPS, Approval, ApprovalCategory
from maxd.json_types import JsonObject
from maxd.notify import payloads
from maxd.notify.notifier import PushNotifier
from maxd.notify.payloads import APPROVAL_CATEGORY, APPROVAL_DENY_ONLY_CATEGORY
from maxd.run_watchers import RunWatchers
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.goals import ScheduleStore
from maxd.store.push_preferences import PushPreferenceStore
from support.push_fixture import APPROVAL_SECONDS, DEVICE_A, RecordingSender


def _approval(categories: tuple[ApprovalCategory, ...]) -> Approval:
    return Approval(
        id="approval-1",
        run_id="run-1",
        tool="browser_act",
        category=categories[0],
        summary="Pay the invoice",
        status="pending",
        categories=categories,
        created_at="2026-12-14T09:00:00+00:00",
        decided_at=None,
        decided_by_device=None,
        conversation_id="conv-1",
        title_key="browser_submit_form",
    )


def _pushed_category(tmp_path: Path, approval: Approval) -> object:
    async def scenario() -> JsonObject:
        settings = Settings(data_dir=tmp_path)
        devices = DeviceTokenStore(settings.database_path)
        devices.initialize()
        phone = devices.device_id(devices.create_device_token("fixture phone"))
        assert phone is not None
        devices.set_push_token(phone, DEVICE_A, "sandbox")
        sender = RecordingSender("sent")
        notifier = PushNotifier(
            sender,
            devices,
            ScheduleStore(settings.database_path),
            APPROVAL_SECONDS,
            RunWatchers(),
            PushPreferenceStore(settings.database_path),
        )
        await notifier.approval_needed(approval)
        await notifier.wait_idle()
        assert len(sender.sent) == 2  # the alert and its background wake-up (task 407)
        return sender.sent[0][3]

    payload = asyncio.run(scenario())
    assert payload["conversation_id"] == "conv-1"
    return cast(JsonObject, payload["aps"])["category"]


def test_the_notifier_offers_allow_for_categories_every_app_knows(tmp_path: Path) -> None:
    """Found in review-498-r1: no test covered the notifier passing the
    approval's categories to the payload."""
    assert _pushed_category(tmp_path, _approval(("web_browsing", "payment"))) == APPROVAL_CATEGORY


def test_the_notifier_offers_deny_only_for_a_category_not_yet_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found in review-498-r1: a real category moved into the not-yet set
    must reach the push as Deny only through PushNotifier.approval_needed."""
    known = CATEGORIES_KNOWN_TO_SUPPORTED_APPS - {"payment"}
    monkeypatch.setattr(payloads, "CATEGORIES_KNOWN_TO_SUPPORTED_APPS", known)
    approval = _approval(("web_browsing", "payment"))
    assert _pushed_category(tmp_path, approval) == APPROVAL_DENY_ONLY_CATEGORY
