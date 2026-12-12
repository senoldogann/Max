"""Opening one resolved app, with the owner's front app given back on failure.

Split out of ``maxd.desktop.mac`` (task 323 round 2), which is at its line
limit. The driver resolves the selector and owns activation; this module
owns the launch sequence between them.
"""

import logging
import time
from collections.abc import Callable
from pathlib import Path

from maxd.desktop.apps import AppInfo, InstalledApp, find_running, in_allowed_roots
from maxd.desktop.launch import Apps, Front, give_focus_back, still_running, wait_running
from maxd.desktop.service import DesktopError

_LOG = logging.getLogger(__name__)
#: Added to the failure when the give-back itself failed: the owner's app
#: may or may not be in front again.
RESTORE_UNCONFIRMED_NOTE = " The app you had in front may not have been brought back."


def open_resolved(
    apps: Apps,
    frontmost: Front,
    resolved: InstalledApp,
    home: Path,
    bring_in: Callable[[AppInfo | None, AppInfo], str],
    focus_settle_s: float,
) -> str:
    """Launch ``resolved`` when it is not running, then bring it in.

    Only the resolved bundle's exact path is launched, in the background,
    before the checked activation. The owner's front app is given back
    once on every failure after that, whatever raised, and the failure
    itself propagates: a give-back that fails too is logged and never
    replaces it (task 323 rounds 2 and 3).
    """
    owner = frontmost.frontmost_app()

    def give_back() -> str | None:
        try:
            return give_focus_back(
                apps,
                frontmost,
                owner,
                resolved.bundle_id,
                focus_settle_s,
                time.monotonic,
                time.sleep,
                home,
            )
        except (DesktopError, OSError) as error:
            _LOG.warning(
                "desktop_restore_errored",
                extra={"bundle_id": resolved.bundle_id, "error_type": type(error).__name__},
            )
            return RESTORE_UNCONFIRMED_NOTE

    try:
        running = find_running(apps.running(), resolved.bundle_id)
        if running is not None and running.path and not in_allowed_roots(running.path, home):
            # A running debug build is not the installed app.
            raise DesktopError(
                f"{resolved.bundle_id} is running from {running.path}, outside "
                "the folders Max may open apps from, so it was not opened."
            )
        if running is None:
            apps.launch(resolved.path, True, resolved.bundle_id)
            running = wait_running(apps, resolved.bundle_id, time.monotonic, time.sleep)
            if not still_running(apps, running.pid):
                raise DesktopError(f"{resolved.bundle_id} quit right after starting. Try again.")
        return bring_in(owner, running)
    except DesktopError as error:
        note = give_back()
        if note is None:
            raise
        raise DesktopError(f"{error}{note}") from None
    except BaseException:
        # Not a handler: the give-back, then the same error goes on.
        give_back()
        raise
