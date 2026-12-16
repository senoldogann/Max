"""A feed item's picture, fetched under the run's own permission gate (task 909).

Split from :mod:`maxd.api.run_execute` (the 400-line limit). The cited links
come from the model's reply, which may carry text an attacker wrote, so each
address and each redirect goes through the same gate check a card picture
does, and a run that read untrusted text fetches nothing.
"""

import asyncio
import logging

from maxd.agent.run_context import RunContext
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.picture_gate import picture_authorizer
from maxd.api.run_stream import RunOutcome, RunPlan, RunToolAccess
from maxd.approvals.broker import ApprovalBroker
from maxd.media.feed_picture import FeedPictures
from maxd.providers.base import Done
from maxd.settings import Settings
from maxd.store.feed import is_feed_item_run, set_feed_picture
from maxd.store.policy import PolicyStore

logger = logging.getLogger(__name__)


async def store_feed_picture(
    settings: Settings,
    broker: ApprovalBroker,
    plan: RunPlan,
    run: RunContext,
    outcome: RunOutcome,
) -> None:
    """Store the feed item's picture from its cited links; never fail the run.

    Called while the run's tool lease is held, so the gate sees the run as
    live. No picture without tool access (nothing to ask), and none once
    untrusted text has entered the run's conversation.
    """
    if not isinstance(outcome.event, Done) or not outcome.reply:
        return
    access = plan.access
    if not isinstance(access, RunToolAccess) or run.taint.is_set():
        return
    try:
        if not await asyncio.to_thread(is_feed_item_run, settings.database_path, run.run_id):
            return
        gate = ApprovalGate(broker, access.tokens, PolicyStore(settings.database_path))
        picture = await FeedPictures.on_this_mac(settings).for_reply(
            outcome.reply, picture_authorizer(gate, run)
        )
        if picture is not None:
            await asyncio.to_thread(set_feed_picture, settings.database_path, run.run_id, picture)
    except Exception:
        logger.warning("feed_picture_failed", extra={"run_id": run.run_id}, exc_info=True)
