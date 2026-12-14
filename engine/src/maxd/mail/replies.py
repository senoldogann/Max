"""Replies to drafts Max saved come back to the chat that drafted them.

Routing is pure: a reply belongs to the first saved draft its
In-Reply-To or References name, by Message-ID only, never by subject or
sender, so a reply can never land in the wrong chat. The sweep runs only
while drafts from the last ``WATCH_DAYS`` exist and only while Mail is
already running: it never launches Mail, and a draft existing means the
owner already let Max control Mail, so it never raises the Automation
prompt either. Nothing about a reply is logged but a count.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from maxd.mail.adapter import AppleMail
from maxd.mail.logic import IncomingReply, MailError
from maxd.rich_items import ITEMS_SCHEMA, encode_items, mail_reply_item
from maxd.store.mail_drafts import MailDraftStore, PendingDraft, ReplyNotice

logger = logging.getLogger(__name__)

#: How long after it was saved a draft still routes its replies.
WATCH_DAYS = 30
#: How often the sweep looks at the inbox while drafts are pending.
SWEEP_INTERVAL_SECONDS = 300.0
#: How long one sweep may wait on Mail.
SWEEP_TIMEOUT_SECONDS = 90.0


@dataclass(frozen=True, slots=True)
class RoutedReply:
    reply: IncomingReply
    draft: PendingDraft


def route_replies(
    replies: Sequence[IncomingReply], drafts: Sequence[PendingDraft]
) -> tuple[RoutedReply, ...]:
    """Each reply paired with the draft it answers; unmatched replies drop."""
    by_id = {draft.message_id: draft for draft in drafts}
    routed: list[RoutedReply] = []
    for reply in replies:
        if reply.message_id in by_id:
            # The draft itself (sent to the owner's own address) is no reply.
            continue
        draft = next((by_id[ref] for ref in reply.refers_to if ref in by_id), None)
        if draft is not None:
            routed.append(RoutedReply(reply, draft))
    return tuple(routed)


def reply_notice(routed: RoutedReply) -> ReplyNotice:
    """The chat message that says a reply arrived, with its card."""
    item = mail_reply_item(
        f"mail_{routed.reply.message_id[:100]}",
        routed.reply.sender,
        routed.reply.subject,
        routed.reply.message_id,
    )
    return ReplyNotice(item.fallback, encode_items([item]), ITEMS_SCHEMA)


class MailReplyWatch:
    def __init__(self, store: MailDraftStore, mail: AppleMail, now: Callable[[], datetime]) -> None:
        self._store = store
        self._mail = mail
        self._now = now

    def sweep(self) -> int:
        """One blocking pass; how many replies it posted."""
        drafts = self._store.pending(self._now() - timedelta(days=WATCH_DAYS))
        if not drafts:
            return 0
        found = self._mail.replies(
            tuple(draft.message_id for draft in drafts), drafts[0].created_at
        )
        if found is None:
            return 0
        posted = 0
        for routed in route_replies(found, drafts):
            if self._store.deliver(routed.draft, routed.reply.message_id, reply_notice(routed)):
                posted += 1
        return posted

    async def sweep_once(self) -> None:
        """One pass off the event loop; a failure is logged by its kind only."""
        try:
            posted = await asyncio.wait_for(asyncio.to_thread(self.sweep), SWEEP_TIMEOUT_SECONDS)
        except (MailError, TimeoutError, OSError, sqlite3.Error) as error:
            logger.warning("mail_reply_sweep_failed", extra={"error": error.__class__.__name__})
            return
        if posted:
            logger.info("mail_replies_posted", extra={"count": posted})

    async def run_forever(self, interval: float = SWEEP_INTERVAL_SECONDS) -> None:
        while True:
            await self.sweep_once()
            await asyncio.sleep(interval)
