"""Opening one resolved app, with the owner's front app given back on failure.

Split out of ``maxd.desktop.mac`` (task 323 round 2), which is at its line
limit. The driver resolves the selector and owns activation; this module
owns the launch sequence between them.
"""

import logging
import time
from collections.abc import Callable
from pathlib import Path

from maxd.desktop.app_id import NOT_AN_APP, is_app_identifier, is_bundle_id
from maxd.desktop.apps import (
    AppInfo,
    InstalledApp,
    choose_installed,
    find_running,
    in_allowed_roots,
    is_running,
    names_max,
    refusal_message,
    same_bundle,
)
from maxd.desktop.launch import Apps, Front, activate, still_running, wait_running
from maxd.desktop.service import SELF_CONTROL_DENIED, DesktopError, DesktopRefusal, hard_denied

_LOG = logging.getLogger(__name__)
#: Added to the failure when the give-back itself failed: the owner's app
#: may or may not be in front again.
RESTORE_UNCONFIRMED_NOTE = " The app you had in front may not have been brought back."
#: A Stop or a cancel seen between two polls of an open (review of task 323).
OPEN_STOPPED = "This run has ended, so the app was not brought forward."


def resolve_installed(apps: Apps, app: str, home: Path) -> InstalledApp:
    """The one installed app ``app`` may open; refusals run on its real ID.

    Moved from ``MacDriver`` unchanged (merge of main into task 609, line limit).
    """
    if not is_app_identifier(app):
        raise DesktopError(NOT_AN_APP)
    if names_max(app):
        raise DesktopRefusal(SELF_CONTROL_DENIED, hard_denied())
    if is_bundle_id(app) and (refusal := refusal_message(app)) is not None:
        # A refused ID is refused even when no copy is installed, so
        # the answer stays "do not retry", never "not installed".
        raise DesktopRefusal(refusal, hard_denied(app))
    return choose_installed(app, apps.installed(app), home)


def checked_sleep(
    live: Callable[[], bool], sleep: Callable[[float], None], *, stopped: str
) -> Callable[[float], None]:
    """``sleep`` that first fails when the run has ended.

    An open polls on the single desktop worker; checking the run between
    polls frees that worker at the next poll after a Stop, instead of after
    every launch attempt and settle wait.
    """

    def wait(seconds: float) -> None:
        if not live():
            raise DesktopError(stopped)
        sleep(seconds)

    return wait


def give_focus_back(
    apps: Apps,
    frontmost: Front,
    owner: AppInfo | None,
    bundle: str,
    settle_s: float,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    home: Path,
) -> str | None:
    """After a failed open, put the owner's front app back; a note if not.

    Only when the app that failed to open is the one in front now (it
    stole focus while starting): an owner who moved on by hand keeps
    their choice. A previous app that quit meanwhile is left closed,
    never relaunched.
    """
    if owner is None:
        return None
    front = frontmost.frontmost_app()
    if front is None or front.pid == owner.pid:
        return None
    if not same_bundle(front.bundle_id, bundle):
        return None
    if not is_running(apps.running(), owner.pid):
        _LOG.warning(
            "desktop_restore_skipped",
            extra={"pid": owner.pid, "bundle_id": owner.bundle_id, "reason": "not_running"},
        )
        return " The app you had in front is no longer running, so it was left closed."
    if activate(apps, frontmost, owner, settle_s, clock, sleep, home):
        return None
    _LOG.warning("desktop_restore_failed", extra={"pid": owner.pid, "bundle_id": owner.bundle_id})
    return " The app you had in front could not be brought back."


def _give_back(
    apps: Apps,
    frontmost: Front,
    owner: AppInfo | None,
    bundle_id: str,
    focus_settle_s: float,
    home: Path,
) -> str | None:
    """Give the owner's front app back; the note for the model, or ``None``.

    A give-back that fails with a ``DesktopError`` or an ``OSError`` is
    logged and answered with ``RESTORE_UNCONFIRMED_NOTE``, so it never
    replaces the failure of the open. Any other error propagates.
    """
    try:
        return give_focus_back(
            apps, frontmost, owner, bundle_id, focus_settle_s, time.monotonic, time.sleep, home
        )
    except (DesktopError, OSError) as error:
        _LOG.warning(
            "desktop_restore_errored",
            extra={
                "bundle_id": bundle_id,
                "error_type": type(error).__name__,
                "errno": error.errno if isinstance(error, OSError) else None,
            },
        )
        return RESTORE_UNCONFIRMED_NOTE


def open_resolved(
    apps: Apps,
    frontmost: Front,
    resolved: InstalledApp,
    home: Path,
    bring_in: Callable[[AppInfo | None, AppInfo], str],
    focus_settle_s: float,
    sleep: Callable[[float], None],
) -> str:
    """Launch ``resolved`` when it is not running, then bring it in.

    Only the resolved bundle's exact path is launched, in the background,
    before the checked activation. The owner's front app is given back
    once on every failure after that, whatever raised, and the failure
    itself propagates: a give-back that fails with a ``DesktopError`` or
    an ``OSError`` is logged and never replaces it (task 323 rounds 2
    and 3). ``sleep`` is every wait of the launch; the give-back keeps
    its own, so a stopped open still gives the owner's app back.
    """
    owner = frontmost.frontmost_app()
    bundle_id = resolved.bundle_id
    try:
        running = find_running(apps.running(), bundle_id)
        if running is not None and running.path and not in_allowed_roots(running.path, home):
            # A running debug build is not the installed app.
            raise DesktopError(
                f"{bundle_id} is running from {running.path}, outside "
                "the folders Max may open apps from, so it was not opened."
            )
        if running is None:
            apps.launch(resolved.path, True, bundle_id, sleep)
            running = wait_running(apps, bundle_id, time.monotonic, sleep)
            if not still_running(apps, running.pid):
                raise DesktopError(f"{bundle_id} quit right after starting. Try again.")
        return bring_in(owner, running)
    except DesktopError as error:
        note = _give_back(apps, frontmost, owner, bundle_id, focus_settle_s, home)
        if note is None:
            raise
        raise DesktopError(f"{error}{note}") from None
    except BaseException:
        # Not a handler: the give-back, then the same error goes on.
        _give_back(apps, frontmost, owner, bundle_id, focus_settle_s, home)
        raise
