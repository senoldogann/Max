"""Which path an input step takes, and sending it that way (task 609).

Accessibility first, as before. A step that needs events then goes one of
three ways per step: through cua-driver in the background when available,
taking neither the owner's pointer nor focus; on the owner's real pointer
and keyboard only while the owner is away, target brought forward and
pointer put back; otherwise pid-targeted events, as before. Presence is
checked before each step, so an owner who returns mid-batch gets their
pointer back at the next boundary. The guards (refused apps, Max itself,
protected documents, the approval gate) run in the driver before dispatch;
nothing here weakens them, and the cua path never brings the target forward.
"""

import re
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from maxd.desktop import cua, cua_check, native_input
from maxd.desktop.ax import AX
from maxd.desktop.escape_stop import silence_escape
from maxd.desktop.focus import bring_forward_needed, choose_input_path
from maxd.desktop.front import control_window_frame, same_frame, system_focus
from maxd.desktop.input import Step
from maxd.desktop.launch import Front
from maxd.desktop.presence import DEFAULT_AWAY_AFTER_SECONDS, OwnerPresence
from maxd.desktop.service import ACTION_STOPPED, MAX_BUNDLE_IDS, DesktopError
from maxd.desktop.view import AxNode

AX_NOTE = "Path: ax (accessibility; owner keeps pointer and focus)"
CUA_NOTE = "Path: cua (background, owner keeps pointer and focus)"
_OFF_REASON = "background driver off (MAX_DESKTOP_BACKGROUND_DRIVER=off)"
#: Shortest away threshold honoured; below it the real pointer is taken too readily.
MIN_AWAY_AFTER_SECONDS = 60
_NO_DRIVER_RECHECK_S = 60.0


@dataclass(frozen=True, slots=True)
class BackgroundConfig:
    away_after_s: int
    cua_path: Path
    mode: str  # "auto" or "off"
    #: Why a setting was not honoured, for readiness to surface; ``None``
    #: when accepted. A bad value never raises (it once crashed startup).
    error: str | None = None


def config_from_env(env: Mapping[str, str]) -> BackgroundConfig:
    """Background settings from the environment; never raises (see ``error``)."""
    problems: list[str] = []
    raw_away = env.get("MAX_DESKTOP_AWAY_AFTER_SECONDS", str(DEFAULT_AWAY_AFTER_SECONDS))
    away = DEFAULT_AWAY_AFTER_SECONDS
    # [0-9] only: isdigit() also accepts superscripts and other scripts'
    # digits, which int() then reads as a threshold nobody wrote.
    if re.fullmatch(r"[0-9]{1,9}", raw_away.strip()):
        away = int(raw_away.strip())
        if away < MIN_AWAY_AFTER_SECONDS:
            problems.append(f"MAX_DESKTOP_AWAY_AFTER_SECONDS={raw_away!r} is below "
                            f"the {MIN_AWAY_AFTER_SECONDS}s floor; using it")  # fmt: skip
            away = MIN_AWAY_AFTER_SECONDS
    else:
        problems.append(f"MAX_DESKTOP_AWAY_AFTER_SECONDS must be an integer of "
                        f"{MIN_AWAY_AFTER_SECONDS} or more; got {raw_away!r}")  # fmt: skip
    cua_path = env.get("MAX_DESKTOP_CUA_DRIVER_PATH", cua.DEFAULT_PATH)
    if not cua_path.strip():
        problems.append("MAX_DESKTOP_CUA_DRIVER_PATH must not be empty; using the default")
        cua_path = cua.DEFAULT_PATH
    mode = env.get("MAX_DESKTOP_BACKGROUND_DRIVER", "auto")
    if mode not in {"auto", "off"}:
        problems.append(f"MAX_DESKTOP_BACKGROUND_DRIVER must be off or auto; got {mode!r}")
        mode = "off"  # fail closed: a typo for "off" must not enable the driver
    return BackgroundConfig(away, Path(cua_path).expanduser(), mode,
                            "; ".join(problems) or None)  # fmt: skip


class Presence(Protocol):
    def away(self) -> bool: ...
    def note_own_input(self, began: float, ended: float) -> None: ...


@dataclass(frozen=True, slots=True)
class StepInput:
    """One approved step and everything dispatch needs to send it.
    ``bring_forward`` fronts the target (remembering the owner's app),
    re-guards it, and returns the live node."""

    step: Step
    pid: int
    bundle: str
    node: AxNode | None
    element: object
    root: object
    ax: AX
    events: native_input.Events
    front: Front
    front_bundle: str | None
    front_pid: int | None
    bring_forward: Callable[[], AxNode | None]
    live: Callable[[], bool]


class InputPaths:
    """The cua driver, the owner's presence, and per-step dispatch."""

    def __init__(self, config: BackgroundConfig, presence: Presence | None = None,
                 resolver: Callable[[], cua.BackgroundDriver | cua.NoDriver] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:  # fmt: skip
        self.config = config
        # Fail closed until the Mac idle clock is bound in _interfaces.
        self.presence: Presence = presence or OwnerPresence(lambda: None, clock,
                                                            config.away_after_s)  # fmt: skip
        self.resolver = resolver or (lambda: cua_check.driver_or_why(config.cua_path))
        self.clock = clock
        #: Resolved lazily; a NoDriver answer (failed start included) is
        #: rechecked after a minute, a closed driver resolved next step.
        self.cua_state: cua.BackgroundDriver | cua.NoDriver | None = None
        self._no_driver_at: float | None = None

    def bind_idle(self, idle: Callable[[], float | None]) -> None:
        self.presence = OwnerPresence(idle, self.clock, self.config.away_after_s)

    def _take_driver(self) -> cua.BackgroundDriver | None:
        state, self.cua_state, self._no_driver_at = self.cua_state, None, None
        return None if state is None or isinstance(state, cua.NoDriver) else state

    def close(self) -> None:
        """Close the driver, if one is running; safe to call twice."""
        if (state := self._take_driver()) is not None:
            _call_if_present(state, "close")

    def end_batch(self) -> None:
        """Stop the driver's serve socket between batches, so no other
        same-user process can drive apps through it while it lives; the
        driver is unusable afterwards and resolved fresh next step. A
        cached NoDriver survives, or every batch re-pays a failed start."""
        if isinstance(self.cua_state, cua.NoDriver):
            return
        if (state := self._take_driver()) is not None and not _call_if_present(
                state, "stop_serve"):  # fmt: skip
            _call_if_present(state, "close")

    def _cua(self) -> cua.BackgroundDriver | cua.NoDriver:
        if self.config.mode == "off":
            return cua.NoDriver(_OFF_REASON)
        state = self.cua_state
        if isinstance(state, cua.NoDriver):
            if (self._no_driver_at is None
                    or self.clock() - self._no_driver_at < _NO_DRIVER_RECHECK_S):  # fmt: skip
                return state
            state = None
        elif state is not None and not getattr(state, "alive", True):
            # Close it before dropping it, or proxy and /tmp/maxcua.* leak.
            _call_if_present(state, "close", best_effort=True)
            state = None
        if state is None:
            try:
                state = self.resolver()
            except (DesktopError, OSError):
                # Cached like any cua.NoDriver answer, so every step does not
                # re-pay codesign and the start timeout. Fixed wording:
                # the raw error may carry driver log text.
                state = cua.NoDriver("cua-driver could not start")
            self.cua_state = state
            self._no_driver_at = self.clock() if isinstance(state, cua.NoDriver) else None
        return state

    def dispatch(self, ctx: StepInput) -> str:
        """Send one step; returns its path note for the batch result."""
        action = ctx.step.action
        if action in {"click", "type", "paste"}:
            return self._ax_first(ctx)
        if action == "press":
            native_input.require_focused(ctx.ax, ctx.root, ctx.element)
        return self._event_step(ctx)

    def _ax_first(self, ctx: StepInput) -> str:
        # While Max is in front, pid/ax input fronts the target first
        # (task 208) — unless cua-driver is there, whose point is not
        # taking focus. Resolving only then keeps it off the AX path.
        state: cua.BackgroundDriver | cua.NoDriver | None = None
        if bring_forward_needed(ctx.front_bundle, ctx.bundle, MAX_BUNDLE_IDS):
            state = self._cua()
            _require_live(ctx)  # a stop during resolution sends nothing
            if isinstance(state, cua.NoDriver):
                ctx = self._brought(ctx)
        if ctx.step.action == "click":
            assert ctx.node is not None
            _require_live(ctx)
            handled = native_input.attempt_ax_click(ctx.ax, ctx.element, ctx.node)
        else:
            native_input.require_focused(ctx.ax, ctx.root, ctx.element)
            assert ctx.node is not None and ctx.step.text is not None
            native_input.require_text_field(ctx.node)
            _require_live(ctx)
            handled = native_input.attempt_ax_type(
                ctx.ax, ctx.element, ctx.step.text, direct=ctx.step.action == "paste"
            )
        return AX_NOTE if handled else self._event_step(ctx, state)

    def _brought(self, ctx: StepInput) -> StepInput:
        node = ctx.bring_forward()
        return replace(ctx, node=node if node is not None else ctx.node,
                       front_bundle=ctx.bundle, front_pid=ctx.pid)  # fmt: skip

    def _event_step(
        self, ctx: StepInput, state: cua.BackgroundDriver | cua.NoDriver | None = None
    ) -> str:
        state = state if state is not None else self._cua()
        _require_live(ctx)  # a stop during resolution sends nothing
        away = self.presence.away()
        if (not isinstance(state, cua.NoDriver) and ctx.step.key is not None
                and cua.cua_key(ctx.step.key) is None):  # fmt: skip
            return self._fallback(ctx, f"key {ctx.step.key!r} is not named by cua-driver")
        path, reason = choose_input_path(not isinstance(state, cua.NoDriver), away,
            state.reason if isinstance(state, cua.NoDriver) else None)  # fmt: skip
        if path == "cua" and not isinstance(state, cua.NoDriver):
            try:
                return self._cua_step(state, ctx)
            except cua.DriverRefused as refused:
                # Nothing was sent; fall back by presence now, and say so.
                return self._fallback(ctx, f"cua-driver refused: {refused.code}")
        if path == "real":
            sent, ctx = self._real(ctx)
            if sent is None:
                return f"Path: real ({reason})"
            self._pid(ctx)
            return f"Path: pid ({sent})"
        self._pid(ctx)
        return f"Path: {path} ({reason})"

    def _fallback(self, ctx: StepInput, why: str) -> str:
        """Cua cannot take this step and sent nothing: real if away, else pid."""
        if self.presence.away():
            sent, ctx = self._real(ctx)
            if sent is None:
                return f"Path: real (owner away; {why})"
            self._pid(ctx)
            return f"Path: pid ({sent}; {why})"
        self._pid(ctx)
        return f"Path: pid (owner present; {why})"

    def _cua_step(self, driver: cua.BackgroundDriver, ctx: StepInput) -> str:
        window = ctx.front.window_frame(ctx.pid)
        if window is None:
            # Nothing was sent; the fallback paths can still reach it.
            raise cua.DriverRefused("The app has no on-screen window for the "
                                "background driver.", "no_on_screen_window")  # fmt: skip
        window_id, bounds = window
        if ctx.element is not None:
            # The chosen window is the app's first layer-0 window; the
            # control must sit in it, or the step lands in another one.
            frame = control_window_frame(ctx.ax, ctx.element)
            if frame is None or not same_frame(frame, bounds):
                raise cua.DriverRefused("The control is not in the app's front window.",
                                    "window_mismatch")  # fmt: skip
        step = ctx.step
        if step.action in {"click", "scroll"}:
            assert ctx.node is not None
            if step.action == "click":
                native_input.require_clickable(ctx.node)
            point = native_input.frame_center(ctx.node)
            pixel = self._pixel(driver, ctx, window_id, bounds, point)
            _require_live(ctx)
            if step.action == "click":
                driver.call("click", cua.click_args(ctx.pid, window_id, *pixel))
            else:
                assert step.delta is not None
                driver.call("scroll", cua.scroll_args(ctx.pid, window_id, *pixel, step.delta))
        elif step.action == "type":
            assert step.text is not None
            self._cua_type(driver, ctx, window_id, step.text)
        else:  # press or key_combo, already checked expressible
            assert step.key is not None
            key, modifiers = cua.cua_key(step.key) or ("", ())
            _require_live(ctx)
            args = cua.key_args(ctx.pid, window_id, key, modifiers)
            if key == "escape" and not modifiers:
                with silence_escape():
                    _require_live(ctx)
                    driver.call("press_key", args)
            else:
                driver.call("press_key", args)
        return CUA_NOTE

    def _pixel(self, driver: cua.BackgroundDriver, ctx: StepInput, window_id: int,
               bounds: tuple[float, float, float, float],
               point: tuple[float, float]) -> tuple[int, int]:  # fmt: skip
        """Capture the window, then place ``point`` in its pixels: the
        driver reads x and y in its last capture's frame."""
        with tempfile.TemporaryDirectory(prefix="max-cua-") as folder:
            shot = driver.call("get_window_state", cua.capture_args(
                ctx.pid, window_id, bounds[2], bounds[3], f"{folder}/w.png"))  # fmt: skip
        return cua.pixel_of(point, cua.frame_of(shot.structured))

    def _cua_type(self, driver: cua.BackgroundDriver, ctx: StepInput,
                  window_id: int, text: str) -> None:  # fmt: skip
        # Same refusal as the event paths: newline/tab can submit or
        # move focus mid-step.
        if "\n" in text or "\t" in text:
            raise DesktopError("This field cannot insert multiline or tabbed text safely.")
        sent = 0
        for chunk in cua.chunks_of(text):
            _require_live(ctx)
            native_input.require_focused(ctx.ax, ctx.root, ctx.element)
            try:
                driver.call("type_text", cua.type_args(ctx.pid, window_id, chunk))
            except cua.DriverRefused as refused:
                if sent == 0:
                    raise
                # Part of the text is in; another path would type it twice.
                raise DesktopError(f"cua-driver typed {sent} of {len(text)} chars "
                    f"and refused the rest ({refused.code}). Look again.") from refused  # fmt: skip
            sent += len(chunk)

    def _send_events(self, ctx: StepInput, poster: native_input.Poster,
                     guard: Callable[[], None] | None = None,
                     real: bool = False) -> None:  # fmt: skip
        _require_live(ctx)

        def checked() -> None:  # a stop lands between chunks / before a chord
            _require_live(ctx)
            if guard is not None:
                guard()

        step = ctx.step
        if step.action == "click":
            assert ctx.node is not None
            native_input.require_clickable(ctx.node)
            point = native_input.pointer_target(ctx.ax, ctx.element, ctx.node, False)
            native_input.click_events(ctx.events, poster, ctx.pid, point)
        elif step.action == "scroll":
            assert ctx.node is not None and step.delta is not None
            point = native_input.pointer_target(ctx.ax, ctx.element, ctx.node, True)
            if real:  # a HID scroll lands under the cursor; warp there first
                native_input.warp_pointer(ctx.events, point)
            native_input.scroll_event(ctx.events, poster, ctx.pid, point, step.delta)
        elif step.action == "type":
            assert step.text is not None
            native_input.type_events(ctx.events, poster, ctx.pid, ctx.ax, ctx.root,
                        ctx.element, step.text, checked)  # fmt: skip
        else:
            assert step.key is not None
            checked()
            native_input.chord_events(ctx.events, poster, ctx.pid, step.key)

    def _pid(self, ctx: StepInput) -> None:
        if bring_forward_needed(ctx.front_bundle, ctx.bundle, MAX_BUNDLE_IDS):
            ctx = self._brought(ctx)
        self._send_events(ctx, native_input.PidPoster(ctx.events))

    def _real(self, ctx: StepInput) -> tuple[str | None, StepInput]:
        """The owner's real pointer and keyboard, owner away: target in
        front, pointer put back, span noted as our own input. Returns
        ``(None, ctx)`` when sent, else ``(why not, ctx)`` unsent; ctx is
        the brought-forward context either way, so a pid fallback never
        re-fronts from a stale one. Presence is rechecked after fronting."""
        location = native_input.pointer_location(ctx.events)
        if location is None:
            # Nothing to warp back to; go to the pid, not a lost pointer.
            return "pointer location unreadable", ctx
        if ctx.front_pid != ctx.pid:
            ctx = self._brought(ctx)
        if not self.presence.away():
            return "owner returned before the step was sent", ctx

        def still_front() -> None:
            # Before each chunk and chord: HID keys land wherever key
            # focus is, and panels take it without changing the front
            # pid. Presence cannot be asked — our keys reset its clock.
            focused_pid, focused_element = system_focus(ctx.ax)
            typing = ctx.step.action == "type"
            if (ctx.front.front_pid() != ctx.pid or focused_pid != ctx.pid
                    or (typing and focused_element != ctx.element)):  # fmt: skip
                raise DesktopError(
                    "The front app changed while typing on the real keyboard; "
                    "stopped, part of the text may be in. Look again." if typing else
                    "The front app changed before the key was sent on the real "
                    "keyboard; nothing was sent. Look again.")  # fmt: skip

        began = self.clock()
        try:
            self._send_events(ctx, native_input.HidPoster(ctx.events), still_front, real=True)
        finally:
            native_input.warp_pointer(ctx.events, location)
            self.presence.note_own_input(began, self.clock())
        return None, ctx


def _require_live(ctx: StepInput) -> None:
    """Raise the stopped error when the run ended; send nothing."""
    if not ctx.live():
        raise DesktopError(ACTION_STOPPED)


def _call_if_present(state: cua.BackgroundDriver, name: str, best_effort: bool = False) -> bool:
    """Call ``state.<name>()`` when the driver has it; whether it ran."""
    method = getattr(state, name, None)
    if not callable(method):
        return False
    try:
        method()
    except Exception:
        if not best_effort:  # a dead driver's close must not block a fresh one
            raise
    return True
