"""One private daily Ideas alert, using the existing strict APNs sender."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from typing import Protocol

from maxd.erase_generation import ERASE_GENERATION
from maxd.ideas.delivery import IdeaDelivery, Outcome, delivery_day
from maxd.ideas.push_settings import IdeaPushSettings
from maxd.ideas.store import IdeaStore
from maxd.json_types import JsonObject
from maxd.notify.payloads import daily_ideas_payload
from maxd.notify.sender import PushOptions
from maxd.settings import PushEnvironment
from maxd.store import DeviceTokenStore
from maxd.store.tokens import PushTarget

_LOG = logging.getLogger(__name__)
# Never let APNs keep a notification until after Max's quiet-hours decision.
_OPTIONS = PushOptions(0, None)


class StrictSender(Protocol):
    async def send_strict(
        self, device_token: str, environment: PushEnvironment, options: PushOptions,
        payload: JsonObject,
    ) -> tuple[Outcome, int | None]: ...  # fmt: skip


@dataclass(frozen=True, slots=True)
class DailyIdeaPush:
    ideas: IdeaStore
    ledger: IdeaDelivery
    settings: IdeaPushSettings
    devices: DeviceTokenStore
    sender: StrictSender
    clock: Callable[[], datetime]
    zone: Callable[[], str]
    running: Callable[[], bool]
    #: A client in the foreground already sees the ideas (task 884);
    #: the claim waits for a later tick instead of spending the day.
    foreground: Callable[[], bool] = field(default=lambda: False)

    def _ready(self, now: datetime, zone: str) -> bool:
        return self.settings.enabled() and not self.settings.paused(now, zone)

    def stage(self, idea_ids: tuple[str, ...], now: datetime) -> None:
        """Called under the idea file's writer lock before replacing it."""
        try:
            if self._ready(now, self.zone()):
                self.ledger.stage(idea_ids, now)
        except (sqlite3.Error, OSError):
            # A push ledger outage must not lose the actual suggestions.
            _LOG.warning("daily_idea_push_not_staged")

    def _targets(self) -> list[PushTarget]:
        return list(dict.fromkeys(self.devices.push_targets()))

    def _sendable(self, idea_id: str, day: str, target: PushTarget) -> bool:
        now, zone = self.clock(), self.zone()
        return (
            delivery_day(now, zone) == day
            and self._ready(now, zone)
            and self.ledger.remains_open(self.ideas, idea_id)
            and target in self.devices.push_targets()
        )

    async def deliver(self) -> None:
        """Reserve once before sending; never replay an uncertain outcome."""
        if not self.running() or self.foreground():
            return
        generation = ERASE_GENERATION.current()
        now, zone = self.clock(), self.zone()
        targets = await asyncio.to_thread(self._targets)
        idea_id = await asyncio.to_thread(
            self.ledger.claim_if_ready, self.ideas, now, zone, bool(targets),
            partial(self._ready, now, zone),
        )  # fmt: skip
        day = delivery_day(now, zone)
        if day is not None and idea_id is not None:
            await self._send_batch(idea_id, day, targets, generation)

    async def _send_batch(
        self, idea_id: str, day: str, targets: list[PushTarget], generation: int
    ) -> None:
        outcome: Outcome = "failed"
        status: int | None = None
        payload = daily_ideas_payload()
        for target in targets:
            eligible = await asyncio.to_thread(self._sendable, idea_id, day, target)
            if not self.running() or ERASE_GENERATION.moved_since(generation):
                break
            if not eligible:
                continue
            result, code = await self.sender.send_strict(
                target.token, target.environment, _OPTIONS, payload
            )
            if result == "accepted" and outcome != "accepted":
                # Preserve the first APNs acceptance even if shutdown cancels a later target.
                await asyncio.to_thread(self.ledger.record, idea_id, result, code, self.clock())
                outcome = "accepted"
            elif outcome == "failed":
                outcome, status = result, code
        if outcome != "accepted":
            await asyncio.to_thread(self.ledger.record, idea_id, outcome, status, self.clock())
