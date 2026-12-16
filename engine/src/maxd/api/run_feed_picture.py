"""A feed item's picture, fetched under the run's own permission gate (task 909).

Split from :mod:`maxd.api.run_execute` (the 400-line limit). The cited links
come from the model's reply, which may carry text an attacker wrote, so each
address and each redirect goes through the same gate check a card picture
does, and a run that read untrusted text fetches nothing.
"""

import asyncio
import logging
import sqlite3

from maxd.agent.run_context import RunContext
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.picture_gate import picture_authorizer
from maxd.api.run_stream import RunOutcome, RunPlan, RunToolAccess
from maxd.approvals.broker import ApprovalBroker
from maxd.media.feed_picture import FeedPictures
from maxd.providers.base import Done
from maxd.settings import Settings
from maxd.store.feed import is_feed_item_run
from maxd.store.policy import PolicyStore

logger = logging.getLogger(__name__)


async def resolve_feed_picture(
    settings: Settings,
    broker: ApprovalBroker,
    plan: RunPlan,
    run: RunContext,
    outcome: RunOutcome,
) -> str | None:
    """Resolve the feed item's picture before the commit, under the run's gate.

    Called while the run's tool lease is held, so the gate sees the run as
    live. No picture without tool access (nothing to ask), and none once
    untrusted text has entered the run's conversation. The commit only writes
    the returned id.
    """
    if not isinstance(outcome.event, Done) or not outcome.reply:
        return None
    access = plan.access
    if not isinstance(access, RunToolAccess) or run.taint.is_set():
        return None
    try:
        if not await asyncio.to_thread(is_feed_item_run, settings.database_path, run.run_id):
            return None
        gate = ApprovalGate(broker, access.tokens, PolicyStore(settings.database_path))
        return await FeedPictures.on_this_mac(settings).for_reply(
            outcome.reply, picture_authorizer(gate, run)
        )
    except (sqlite3.Error, OSError, TimeoutError):
        logger.warning("feed_picture_failed", extra={"run_id": run.run_id})
        return None
