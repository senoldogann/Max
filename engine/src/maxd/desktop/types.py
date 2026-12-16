"""The values a desktop step is resolved, prepared and reported as.

Split out of ``service.py`` for the file-size limit (task 609 review
finding 12); ``service`` re-exports every name here, so existing imports
keep working.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from maxd.action_identity import ActionIdentity

# Errors and the typed observations live in main's split modules (task
# 610); they are re-exported here so one class backs every import path.
from maxd.desktop.errors import ACTION_STOPPED as ACTION_STOPPED
from maxd.desktop.errors import DesktopError as DesktopError
from maxd.desktop.errors import DesktopRefusal as DesktopRefusal
from maxd.desktop.errors import hard_denied as hard_denied
from maxd.desktop.input import Step
from maxd.desktop.protected import system_refused
from maxd.desktop.service_types import LookBase as LookBase
from maxd.desktop.service_types import PreparedControl as PreparedControl
from maxd.desktop.service_types import ResolvedApp as ResolvedApp
from maxd.desktop.service_types import Snapshot as Snapshot
from maxd.desktop.service_types import Target as Target
from maxd.desktop.view.fence import LOOK_MAX_CHARS as LOOK_MAX_CHARS

if TYPE_CHECKING:
    from maxd.desktop.apps import AppInfo
    from maxd.desktop.ax import AX
    from maxd.desktop.background import InputPaths, StepInput
    from maxd.desktop.launch import Front
    from maxd.desktop.native_input import Events
    from maxd.desktop.view import AxNode

#: Max's own bundle ids, named once: desktop_act against either is
#: hard-denied at the gate and again, by bundle id and pid, right before
#: native input, whatever the policy or an approval says
#: (docs/permissions.md). Max merely being in front is not refused: the
#: target comes forward for the input (task 208). The agent id is
#: MaxAgent's, the launcher that starts maxd (apps/agent/).
MAX_BUNDLE_IDS: tuple[str, str] = ("dev.senoldogan.max", "dev.senoldogan.max.agent")
#: Only for a target that is Max itself, so "do not retry" stays true.
SELF_CONTROL_DENIED = "Max cannot control itself. Do not retry this or an equivalent action."
#: How old the snapshot behind a skeleton may be when a region of it is
#: expanded. The expansion reads the snapshot already held, so past this the
#: region it shows may no longer be what is on screen.
EXPAND_MAX_AGE_SECONDS: float = 30.0
#: Said when the held snapshot is too old to expand from.
EXPAND_STALE = "Look at the app again before expanding a region of it."
#: Steps that name an app instead of a ref, and bring it to the front. Each
#: runs on its own, never in a batch.
APP_STEPS = frozenset({"focus", "open"})
#: Steps that act on the looked-at app as a whole, with no ref: a menu
#: path or a key combination. They need a look first, like a ref step.
WHOLE_APP_STEPS = frozenset({"menu", "key_combo"})
_BUNDLE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{1,199}\Z")


def bundle_of(app: AppInfo) -> str:
    """The app's bundle id, refusing system apps and unreadable ids."""
    bundle = app.bundle_id
    if bundle and system_refused(bundle):
        raise DesktopRefusal(
            "This Mac app is not available for desktop control.", hard_denied(bundle)
        )
    if not bundle or not _BUNDLE_ID.fullmatch(bundle):
        raise DesktopError("This Mac app is not available for desktop control.")
    return bundle


def live_front(frontmost: Front) -> AppInfo:
    """The live front app; fails closed when none can be read."""
    front = frontmost.frontmost_app()
    if front is None:
        raise DesktopError("There is no front Mac app.")
    return front


def input_paths_from_env(env: Mapping[str, str]) -> tuple[InputPaths, str | None]:
    """The input paths for ``env``, plus a config error instead of raising.

    A bad ``MAX_DESKTOP_*`` value must not take the daemon down at
    MacDriver construction; it is reported through desktop readiness
    (task 609 review finding 14) and the fallback config is never used
    for input, because readiness refuses first. The background import
    is local: ``background`` imports ``service``, which imports here.
    """
    from maxd.desktop.background import BackgroundConfig, InputPaths, config_from_env
    from maxd.desktop.cua import DEFAULT_PATH
    from maxd.desktop.presence import DEFAULT_AWAY_AFTER_SECONDS

    try:
        return InputPaths(config_from_env(env)), None
    except DesktopError as error:
        fallback = BackgroundConfig(DEFAULT_AWAY_AFTER_SECONDS, Path(DEFAULT_PATH), "auto")
        return InputPaths(fallback), str(error)


def step_input(
    step: Step, snapshot: Snapshot, bundle: str, node: AxNode | None,
    element: object, root: object, native: tuple[AX, Events, Front],
    owner: AppInfo, bring: Callable[[], AxNode | None], live: Callable[[], bool],
    leave_owner_focus: Callable[[], None],
) -> StepInput:  # fmt: skip
    """One approved step for input-path dispatch (moved from ``MacDriver``).
    The import is local for the same cycle as ``input_paths_from_env``."""
    from maxd.desktop.background import StepInput

    ax, events, frontmost = native
    return StepInput(step, snapshot.pid, bundle, node, element, root, ax, events,
                     frontmost, owner.bundle_id, owner.pid, bring, live,
                     leave_owner_focus)  # fmt: skip


def config_readiness_error(raw: str | None, config: object) -> str | None:
    """Why desktop input is not ready, from a bad env value, or None.

    The error may arrive as the captured construction error or as a
    field on the background config; only the variable name (fixed
    text) is ever shown, never the raw value.
    """
    if raw is None:
        for name in ("error", "config_error", "readiness_error", "env_error"):
            value = getattr(config, name, None)
            if value:
                raw = str(value)
                break
    if raw is None:
        return None
    found = re.search(r"MAX_DESKTOP_[A-Z_]+", raw)
    variable = found.group(0) if found else "a MAX_DESKTOP_* variable"
    return f"Desktop is not ready: {variable} has an invalid value. Fix it and restart Max."


@dataclass(frozen=True, slots=True)
class StepOutcome:
    """What one applied step did: the bundle a focus or open step brought
    forward, and the path note an input step took (task 609)."""

    focused: str | None = None
    path_note: str | None = None


def whole_app_identity(app: str, step: Step) -> ActionIdentity:
    """What a menu or key_combo step is approved as: its app and item or keys."""
    if step.action == "menu" and step.path is not None:
        return ActionIdentity(app, "AXMenuItem", " > ".join(step.path), ())
    return ActionIdentity(app, None, step.key, ())


class Driver(Protocol):
    def identify(self, app: str | None) -> str: ...
    def window_key(self, app: str | None) -> int | None: ...
    def resolve_open(self, app: str) -> ResolvedApp: ...
    def read(self, app: str | None) -> Snapshot: ...
    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl: ...
    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl: ...
    def focus(self, app: str) -> str: ...
    def open(self, app: str, live: Callable[[], bool]) -> str: ...
    def restore_focus(self) -> str | None: ...

    # A driver may also define close() -> None; DesktopService.close
    # calls it when present (task 609 review finding 10). It is not in
    # the protocol: test drivers without processes to release omit it.
