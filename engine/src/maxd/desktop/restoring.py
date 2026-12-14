"""Giving the owner's front app back after a focus or open step.

Split out of ``maxd.desktop.mac`` (task 368), which was over its line
limit. The driver remembers whose app was in front and which app it
activated; this module puts the owner's app back.
"""

import logging
import time
from pathlib import Path

from maxd.desktop.apps import AppInfo, is_running
from maxd.desktop.focus import restore_needed
from maxd.desktop.launch import Apps, Front, activate
from maxd.desktop.service import DesktopError

_LOG = logging.getLogger(__name__)


def restore_owner_focus(
    apps: Apps,
    frontmost: Front,
    owner: AppInfo,
    activated: str,
    settle_s: float,
    home: Path,
) -> str | None:
    """Put the app the owner had in front back in front; its bundle or None.

    Only when the app this step activated is still in front: an owner
    who moved on by hand keeps the app they chose. A restore that cannot
    activate the owner's app raises, so the caller never reports a focus
    that did not happen.
    """
    front = frontmost.frontmost_app()
    if not restore_needed(owner.bundle_id, activated, front.bundle_id if front else None):
        return None
    bundle = owner.bundle_id
    if not bundle:
        return None
    if not is_running(apps.running(), owner.pid):
        # Never relaunch the owner's app during a restore.
        _LOG.warning(
            "desktop_restore_skipped",
            extra={"pid": owner.pid, "bundle_id": bundle, "reason": "not_running"},
        )
        raise DesktopError(
            "The Mac app the owner had in front is no longer running, so it was left closed."
        )
    if not activate(apps, frontmost, owner, settle_s, time.monotonic, time.sleep, home):
        _LOG.warning("desktop_restore_failed", extra={"pid": owner.pid, "bundle_id": bundle})
        raise DesktopError("The Mac app the owner had in front could not be brought back.")
    return bundle
