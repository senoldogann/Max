"""Which path an input step takes, and sending it that way (task 609).

Accessibility first, as before. A step that needs events then goes one
of three ways, chosen at perform time for each step: through cua-driver
in the background when it is available, taking neither the owner's
pointer nor focus; on the owner's real pointer and keyboard only while
the owner is away, with the target brought forward and the pointer put
back; otherwise pid-targeted events, as before. Presence is checked
before each step, so an owner who returns mid-batch gets their pointer
back at the next step boundary.

The guards (refused apps, Max itself, protected documents, the approval
gate) run in the driver before dispatch is reached; nothing here
weakens them, and the cua path never brings the target forward.
"""

import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from maxd.desktop.ax import AX
from maxd.desktop.cua import (
    DEFAULT_PATH,
    BackgroundDriver,
    DriverRefused,
    NoDriver,
    capture_args,
    chunks_of,
    click_args,
    cua_key,
    driver_or_why,
    frame_of,
    key_args,
    pixel_of,
    scroll_args,
    type_args,
)
from maxd.desktop.focus import bring_forward_needed, choose_input_path
from maxd.desktop.input import Step
from maxd.desktop.launch import Front
from maxd.desktop.native_input import (
    Events,
    HidPoster,
    PidPoster,
    Poster,
    attempt_ax_click,
    attempt_ax_type,
    chord_events,
    click_events,
    frame_center,
    pointer_location,
    pointer_target,
    require_clickable,
    require_focused,
    require_text_field,
    scroll_event,
    type_events,
    warp_pointer,
)
from maxd.desktop.presence import DEFAULT_AWAY_AFTER_SECONDS, OwnerPresence
from maxd.desktop.service import ACTION_STOPPED, MAX_BUNDLE_IDS, DesktopError
from maxd.desktop.view import AxNode

AX_NOTE = "Path: ax (accessibility; owner keeps pointer and focus)"
CUA_NOTE = "Path: cua (background, owner keeps pointer and focus)"
_OFF_REASON = "background driver off (MAX_DESKTOP_BACKGROUND_DRIVER=off)"


@dataclass(frozen=True, slots=True)
class BackgroundConfig:
    away_after_s: int
    cua_path: Path
    mode: str  # "auto" or "off"


def config_from_env(env: Mapping[str, str]) -> BackgroundConfig:
    """The background settings from the environment; an invalid value is
    an error naming its variable, never a silent fallback."""
    raw_away = env.get("MAX_DESKTOP_AWAY_AFTER_SECONDS", str(DEFAULT_AWAY_AFTER_SECONDS))
    if not raw_away.strip().isdigit():
        raise DesktopError(
            f"MAX_DESKTOP_AWAY_AFTER_SECONDS must be an integer of 0 or more; got {raw_away!r}."
        )
    cua_path = env.get("MAX_DESKTOP_CUA_DRIVER_PATH", DEFAULT_PATH)
    if not cua_path.strip():
        raise DesktopError("MAX_DESKTOP_CUA_DRIVER_PATH must not be empty.")
    mode = env.get("MAX_DESKTOP_BACKGROUND_DRIVER", "auto")
    if mode not in {"auto", "off"}:
        raise DesktopError(f"MAX_DESKTOP_BACKGROUND_DRIVER must be off or auto; got {mode!r}.")
    return BackgroundConfig(int(raw_away), Path(cua_path).expanduser(), mode)


class Presence(Protocol):
    def away(self) -> bool: ...
    def note_own_input(self, began: float, ended: float) -> None: ...


@dataclass(frozen=True, slots=True)
class StepInput:
    """One approved step and everything dispatch needs to send it.

    ``bring_forward`` brings the target in front (remembering the
    owner's app for the batch restore), re-guards it, and returns the
    live node; dispatch decides whether a path needs it.
    """

    step: Step
    pid: int
    bundle: str
    node: AxNode | None
    element: object
    root: object
    ax: AX
    events: Events
    front: Front
    front_bundle: str | None
    front_pid: int | None
    bring_forward: Callable[[], AxNode | None]
    live: Callable[[], bool]


class InputPaths:
    """The cua driver, the owner's presence, and per-step dispatch."""

    def __init__(
        self,
        config: BackgroundConfig,
        presence: Presence | None = None,
        resolver: Callable[[], BackgroundDriver | NoDriver] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        # Fail closed until the Mac idle clock is bound in _interfaces.
        self.presence: Presence = presence or OwnerPresence(
            lambda: None, clock, config.away_after_s
        )
        self.resolver = resolver or (lambda: driver_or_why(config.cua_path))
        self.clock = clock
        #: The resolved driver or why there is none; resolved lazily. A
        #: NoDriver answer is rechecked after a minute, so installing the
        #: driver is picked up without restarting Max; a closed driver is
        #: resolved again on the next step.
        self.cua_state: BackgroundDriver | NoDriver | None = None
        self._no_driver_at: float | None = None

    def bind_idle(self, idle: Callable[[], float | None]) -> None:
        self.presence = OwnerPresence(idle, self.clock, self.config.away_after_s)

    def _cua(self) -> BackgroundDriver | NoDriver:
        if self.config.mode == "off":
            return NoDriver(_OFF_REASON)
        state = self.cua_state
        if isinstance(state, NoDriver):
            if self._no_driver_at is None or self.clock() - self._no_driver_at < 60:
                return state
            state = None
        elif state is not None and not getattr(state, "alive", True):
            state = None
        if state is None:
            state = self.resolver()
            self.cua_state = state
            self._no_driver_at = self.clock() if isinstance(state, NoDriver) else None
        return state

    def dispatch(self, ctx: StepInput) -> str:
        """Send one step; returns its path note for the batch result."""
        action = ctx.step.action
        if action in {"click", "type"}:
            return self._ax_first(ctx)
        if action == "press":
            require_focused(ctx.ax, ctx.root, ctx.element)
        return self._event_step(ctx)

    def _ax_first(self, ctx: StepInput) -> str:
        # While Max is in front, pid/ax input brings the target forward
        # first (task 208) — unless cua-driver is there, whose whole
        # point is not taking focus. Resolving it here, only in that
        # case, keeps the check off the common AX path.
        state: BackgroundDriver | NoDriver | None = None
        if bring_forward_needed(ctx.front_bundle, ctx.bundle, MAX_BUNDLE_IDS):
            state = self._cua()
            if isinstance(state, NoDriver):
                ctx = self._brought(ctx)
        if ctx.step.action == "click":
            assert ctx.node is not None
            handled = attempt_ax_click(ctx.ax, ctx.element, ctx.node)
        else:
            require_focused(ctx.ax, ctx.root, ctx.element)
            assert ctx.node is not None and ctx.step.text is not None
            require_text_field(ctx.node)
            handled = attempt_ax_type(ctx.ax, ctx.element, ctx.step.text)
        return AX_NOTE if handled else self._event_step(ctx, state)

    def _brought(self, ctx: StepInput) -> StepInput:
        node = ctx.bring_forward()
        return replace(
            ctx,
            node=node if node is not None else ctx.node,
            front_bundle=ctx.bundle,
            front_pid=ctx.pid,
        )

    def _event_step(self, ctx: StepInput, state: BackgroundDriver | NoDriver | None = None) -> str:
        state = state if state is not None else self._cua()
        away = self.presence.away()
        if (
            not isinstance(state, NoDriver)
            and ctx.step.key is not None
            and cua_key(ctx.step.key) is None
        ):
            return self._fallback(ctx, f"key {ctx.step.key!r} is not named by cua-driver")
        path, reason = choose_input_path(
            not isinstance(state, NoDriver),
            away,
            state.reason if isinstance(state, NoDriver) else None,
        )
        if path == "cua" and not isinstance(state, NoDriver):
            try:
                return self._cua_step(state, ctx)
            except DriverRefused as refused:
                # Nothing was sent; fall back by presence now, and say so.
                return self._fallback(ctx, f"cua-driver refused: {refused.code}")
        if path == "real":
            if self._real(ctx):
                return f"Path: real ({reason})"
            self._pid(ctx)
            return "Path: pid (owner returned before the step was sent)"
        self._pid(ctx)
        return f"Path: {path} ({reason})"

    def _fallback(self, ctx: StepInput, why: str) -> str:
        """The cua path cannot take this step and sent nothing of it:
        the real pointer while the owner is away, else the pid."""
        if self.presence.away() and self._real(ctx):
            return f"Path: real (owner away; {why})"
        self._pid(ctx)
        return f"Path: pid (owner present; {why})"

    def _cua_step(self, driver: BackgroundDriver, ctx: StepInput) -> str:
        window = ctx.front.window_frame(ctx.pid)
        if window is None:
            # Nothing was sent; the fallback paths can still reach it.
            raise DriverRefused(
                "The app has no on-screen window for the background driver.",
                "no_on_screen_window",
            )
        window_id, bounds = window
        step = ctx.step
        if step.action in {"click", "scroll"}:
            assert ctx.node is not None
            if step.action == "click":
                require_clickable(ctx.node)
            point = frame_center(ctx.node)
            pixel = self._pixel(driver, ctx, window_id, bounds, point)
            if step.action == "click":
                driver.call("click", click_args(ctx.pid, window_id, *pixel))
            else:
                assert step.delta is not None
                driver.call("scroll", scroll_args(ctx.pid, window_id, *pixel, step.delta))
        elif step.action == "type":
            assert step.text is not None
            self._cua_type(driver, ctx, window_id, step.text)
        else:  # press or key_combo, already checked expressible
            assert step.key is not None
            key, modifiers = cua_key(step.key) or ("", ())
            driver.call("press_key", key_args(ctx.pid, window_id, key, modifiers))
        return CUA_NOTE

    def _pixel(
        self,
        driver: BackgroundDriver,
        ctx: StepInput,
        window_id: int,
        bounds: tuple[float, float, float, float],
        point: tuple[float, float],
    ) -> tuple[int, int]:
        """Capture the window, then place ``point`` in the capture's pixels:
        the driver reads x and y in its last capture's frame."""
        with tempfile.TemporaryDirectory(prefix="max-cua-") as folder:
            shot = driver.call(
                "get_window_state",
                capture_args(ctx.pid, window_id, bounds[2], bounds[3], f"{folder}/w.png"),
            )
        return pixel_of(point, frame_of(shot.structured))

    def _cua_type(
        self, driver: BackgroundDriver, ctx: StepInput, window_id: int, text: str
    ) -> None:
        sent = 0
        for chunk in chunks_of(text):
            if not ctx.live():
                raise DesktopError(ACTION_STOPPED)
            try:
                driver.call("type_text", type_args(ctx.pid, window_id, chunk))
            except DriverRefused as refused:
                if sent == 0:
                    raise
                # Part of the text is in; another path would type it twice.
                raise DesktopError(
                    f"cua-driver typed {sent} of {len(text)} chars and refused "
                    f"the rest ({refused.code}). Look again."
                ) from refused
            sent += len(chunk)

    def _send_events(
        self, ctx: StepInput, poster: Poster, guard: Callable[[], None] | None = None
    ) -> None:
        step = ctx.step
        if step.action == "click":
            assert ctx.node is not None
            require_clickable(ctx.node)
            point = pointer_target(ctx.ax, ctx.element, ctx.node, False)
            click_events(ctx.events, poster, ctx.pid, point)
        elif step.action == "scroll":
            assert ctx.node is not None and step.delta is not None
            point = pointer_target(ctx.ax, ctx.element, ctx.node, True)
            scroll_event(ctx.events, poster, ctx.pid, point, step.delta)
        elif step.action == "type":
            assert step.text is not None
            type_events(
                ctx.events, poster, ctx.pid, ctx.ax, ctx.root, ctx.element, step.text, guard
            )
        else:
            assert step.key is not None
            chord_events(ctx.events, poster, ctx.pid, step.key)

    def _pid(self, ctx: StepInput) -> None:
        if bring_forward_needed(ctx.front_bundle, ctx.bundle, MAX_BUNDLE_IDS):
            ctx = self._brought(ctx)
        self._send_events(ctx, PidPoster(ctx.events))

    def _real(self, ctx: StepInput) -> bool:
        """The owner's real pointer and keyboard, owner away: target in
        front, pointer put back, the span noted as our own input.

        Presence is rechecked after bringing the target forward, which
        takes a moment; an owner who returned meanwhile keeps their
        pointer and nothing is sent (``False``).
        """
        if ctx.front_pid != ctx.pid:
            ctx = self._brought(ctx)
        if not self.presence.away():
            return False

        def still_front() -> None:
            # Between typing chunks: HID keys land in the front app, so
            # an owner who switched apps mid-type must not receive the
            # rest. Presence cannot be asked here — our own keys reset
            # the idle clock and are only attributed once the span ends.
            if ctx.front.front_pid() != ctx.pid:
                raise DesktopError(
                    "The front app changed while typing on the real keyboard; "
                    "stopped, part of the text may be in. Look again."
                )

        location = pointer_location(ctx.events)
        began = self.clock()
        try:
            self._send_events(ctx, HidPoster(ctx.events), still_front)
        finally:
            if location is not None:
                warp_pointer(ctx.events, location)
            self.presence.note_own_input(began, self.clock())
        return True
