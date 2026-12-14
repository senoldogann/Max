"""The attachment sweep: what no message claimed in a day is deleted.

The same pass repairs the pair the store keeps: a row whose file is gone,
and a stored file whose row is gone (docs/composer-attachments.md,
"Storage, retention and access"). It runs at startup and on a timer, so a
photo the owner picked and then never sent does not sit on the disk forever.
"""

import asyncio
import logging
import time

from maxd.attachments.limits import SWEEP_INTERVAL_SECONDS
from maxd.store.attachments import AttachmentStore

logger = logging.getLogger(__name__)


async def sweep_once(store: AttachmentStore, now: float) -> None:
    """One pass; a store failure is logged and the timer keeps running."""
    try:
        unclaimed, fileless, orphans = await asyncio.to_thread(store.sweep, now)
    except Exception as error:
        logger.error(
            "attachment_sweep_failed",
            extra={"error": error.__class__.__name__},
            exc_info=error,
        )
        return
    if unclaimed or fileless or orphans:
        logger.info(
            "attachment_sweep",
            extra={
                "unclaimed": unclaimed,
                "fileless": fileless,
                "orphan_files": orphans,
            },
        )


async def sweep_forever(store: AttachmentStore, interval: float) -> None:
    """Sweep now, then every ``interval`` seconds until the engine stops."""
    while True:
        await sweep_once(store, time.time())
        await asyncio.sleep(interval)


__all__ = ["SWEEP_INTERVAL_SECONDS", "sweep_forever", "sweep_once"]
