"""Replies to drafts Max saved come back to the chat that drafted them.

Routing is pure: a reply belongs to the first saved draft its
In-Reply-To or References name, by Message-ID only, never by subject or
sender, so a reply can never land in the wrong chat. The sweep runs only
while drafts from the last ``WATCH_DAYS`` exist and only while Mail is
already running: it never launches Mail, and a draft existing means the
owner already let Max control Mail, so it never raises the Automation
prompt either. Nothing about a reply is logged but a count.

Before each sweep the guard is read: a Block on Mac control (or an
unreadable policy), the scheduler hold and a Stop everything in progress
each skip it. A Stop everything that starts during a sweep, and engine
shutdown, stop it before the Mail call and before each chat write.

A notice's text is fixed words: the reply's sender and subject are a
stranger's, so they stay on the card, which never reaches the model.
"""

import asyncio
import logging
import sqlite3
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from maxd.mail.adapter import AppleMail
from maxd.mail.logic import IncomingReply, MailError
from maxd.rich_items import ITEMS_SCHEMA, MAIL_REPLY_TEXT, encode_items, mail_reply_item
from maxd.store.mail_drafts import MailDraftStore, PendingDraft, ReplyNotice

logger = logging.getLogger(__name__)

#: How long after it was saved a draft still routes its replies.
WATCH_DAYS = 30
#: How often the sweep looks at the inbox while drafts are pending.
SWEEP_INTERVAL_SECONDS = 300.0
#: How long one sweep may wait on Mail.
SWEEP_TIMEOUT_SECONDS = 90.0
#: How far before the last sweep the next one looks again, for a reply
#: Mail filed late or a clock step.
SWEEP_OVERLAP = timedelta(hours=1)
#: How much of a sweep one Mail call looks at; the pass pages through a
#: longer window in these slices, oldest first, moving the mark after
#: each one (review-522-r2, finding 4).
SWEEP_SLICE = timedelta(hours=6)
#: A remainder shorter than this joins the slice before it, so a sweep
#: never spends a Mail call on a few milliseconds of inbox.
MIN_SWEEP_SLICE = timedelta(minutes=1)
#: A window this short is scanned whole even if it says it truncated: Mail's
#: date resolution cannot split it further without a loop of calls.
MIN_SPLIT_WINDOW = timedelta(milliseconds=1)


@dataclass(frozen=True, slots=True)
class SweepGuard:
    """What may skip or stop a sweep; each read fails closed.

    ``blocked``: Mac control is Blocked in some mode, or the policy is
    unreadable. ``held``: the scheduler-wide hold is on. ``stopping``: a
    Stop everything or shutdown is in progress. ``stops``: how many Stop
    everything requests have started, so one landing mid-sweep is seen.
    """

    blocked: Callable[[], bool]
    held: Callable[[], bool]
    stopping: Callable[[], bool]
    stops: Callable[[], int]


#: A guard that never skips, for a caller with no policy or launcher.
OPEN_GUARD = SweepGuard(lambda: False, lambda: False, lambda: False, lambda: 0)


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
    """The chat message that says a reply arrived, with its card.

    The text is fixed: sender and subject live only on the card's fields.
    """
    item = mail_reply_item(
        f"mail_{routed.reply.message_id[:100]}",
        routed.reply.sender,
        routed.reply.subject,
        routed.reply.message_id,
    )
    return ReplyNotice(MAIL_REPLY_TEXT, encode_items([item]), ITEMS_SCHEMA)


def sweep_windows(since: datetime, until: datetime) -> list[tuple[datetime, datetime]]:
    """The window ``since``..``until`` as slices, oldest first."""
    windows: list[tuple[datetime, datetime]] = []
    start = since
    while start < until:
        end = min(start + SWEEP_SLICE, until)
        windows.append((start, end))
        start = end
    # A remainder shorter than MIN_SWEEP_SLICE merges into the slice before
    # it, so a sweep never spends a Mail call on a few milliseconds of inbox.
    if len(windows) > 1 and until - windows[-1][0] < MIN_SWEEP_SLICE:
        windows[-2:] = [(windows[-2][0], until)]
    return windows


def sweep_since(
    drafts: Sequence[PendingDraft], last_sweep: datetime | None, now: datetime
) -> datetime:
    """Where a sweep starts: the last sweep less the overlap, never before the oldest draft.

    With no persisted mark (a fresh engine, a first draft or an upgrade from
    the old in-memory mark), the sweep starts at the oldest pending draft and
    pages through it in bounded ``SWEEP_SLICE`` windows, so no reply older
    than 24 h is skipped (review-522-r3, sweep gap). Each completed window
    advances the persisted mark.
    """
    oldest = drafts[0].created_at
    if last_sweep is None:
        return oldest
    return max(oldest, last_sweep - SWEEP_OVERLAP)


class MailReplyWatch:
    def __init__(
        self,
        store: MailDraftStore,
        mail: AppleMail,
        now: Callable[[], datetime],
        guard: SweepGuard = OPEN_GUARD,
    ) -> None:
        self._store = store
        self._mail = mail
        self._now = now
        self._guard = guard
        self._closed = threading.Event()

    def close(self) -> None:
        """Stop the sweep in flight before its next Mail call or chat write."""
        self._closed.set()

    def _may_start(self) -> bool:
        guard = self._guard
        return not (self._closed.is_set() or guard.stopping() or guard.held() or guard.blocked())

    def _cut_short(self, stops: int) -> bool:
        # A Block or the scheduler hold landing mid-sweep is re-read before
        # each deliver (review-522-r2, finding 5), not only at the start.
        return (
            self._closed.is_set()
            or self._guard.stops() != stops
            or self._guard.blocked()
            or self._guard.held()
        )

    def sweep(self) -> int:
        """One blocking pass; how many replies it posted."""
        stops = self._guard.stops()
        if not self._may_start():
            return 0
        started = self._now().astimezone(UTC)
        drafts = self._store.pending(started - timedelta(days=WATCH_DAYS))
        if not drafts or self._cut_short(stops):
            return 0
        ids = tuple(draft.message_id for draft in drafts)
        # Each window is marked done only after its replies are delivered, so
        # a Stop everything, a Block or shutdown mid-pass resumes from the
        # last window it finished and never re-scans from the oldest draft.
        windows = sweep_windows(sweep_since(drafts, self._store.last_sweep(), started), started)
        posted = 0
        while windows:
            if self._cut_short(stops):
                return posted
            start, end = windows.pop(0)
            scan = self._mail.replies(ids, start, end)
            if scan is None:
                return posted
            if scan.truncated and end - start > MIN_SPLIT_WINDOW:
                # The call keeps the newest messages of a window: scan the
                # older half first, so none of its messages goes unseen.
                middle = start + (end - start) / 2
                windows[:0] = [(start, middle), (middle, end)]
                continue
            for routed in route_replies(scan.messages, drafts):
                if self._cut_short(stops):
                    return posted
                if self._store.deliver(routed.draft, routed.reply.message_id, reply_notice(routed)):
                    posted += 1
            self._store.set_last_sweep(end)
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
        """Sweep until cancelled; cancelling also stops the pass in its thread."""
        try:
            while True:
                await self.sweep_once()
                await asyncio.sleep(interval)
        finally:
            # ``wait_for`` cannot stop the worker thread: the flag does.
            self.close()
