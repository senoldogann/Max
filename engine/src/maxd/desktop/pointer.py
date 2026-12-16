"""Max's own coloured pointer on the desktop (task 607).

While ``desktop_act`` runs, the owner sees where Max acts: a blue arrow
glides to each step's target (accessibility steps included, which leave
the owner's pointer where it was), ripples on a click, and carries a
``Max · <action>`` label in the owner's language. It only shows; the
step itself is done exactly as before, and the owner's pointer is never
moved or hidden.

maxd has no AppKit run loop for windows of its own, so a helper process
draws it (``python -m maxd.desktop.pointer_helper``), started by maxd as
its child at the first step that needs it and fed one JSON line per
command (:class:`PointerCommand`): ``move`` glides to a point and, with
``click``, ripples there; ``thinking`` rocks in place with a new label;
``hide`` takes it off the screen at once and answers ``hidden <n>`` on
its output, so a screenshot the model is shown never holds it (the
capture side wraps itself in :meth:`PointerOverlay.hidden`; task 606's
bundle exclusion is the second line, not the only one); ``reveal`` puts
it back; ``rest`` fades it out at once (stop, owner control, run end).
Left alone it fades a few seconds after its last step. Points are screen
points from the top left of the main display, as accessibility frames
report them. The helper takes no permission: it draws, and reads nothing
of the screen. A helper that cannot start only costs the pointer: the
steps go on, with one warning logged. Ported from Dot's pointer
(``dotagent/desktop/pointer.py``) and restyled to the owner's mockup.
"""

import asyncio
import contextlib
import logging
import math
import sys
from collections.abc import AsyncGenerator, Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.desktop.escape_stop import EscapeStop, bound_input
from maxd.desktop.pointer_look import LABEL_CHARS

_LOG = logging.getLogger(__name__)

#: How long maxd waits for the helper to say it hid the pointer before a
#: model screenshot, and for it to stop. A helper that does not answer
#: in time is ended and no pointer is drawn from then on, so a capture
#: never waits for it again.
HIDE_WITHIN_SECONDS = 2.0
_STOP_SECONDS = 2.0
_SEND_WITHIN_SECONDS = 0.25
HIDDEN = "hidden"

#: What a step is said to do on the label, by action and owner language
#: (Turkish and Finnish beside English; anything else reads English).
_DOES: dict[str, dict[str, str]] = {
    "en": {
        "click": "clicks",
        "type": "types into",
        "press": "presses a key in",
        "scroll": "scrolls",
        "focus": "goes to",
        "open": "opens",
        "menu": "opens the menu",
        "key_combo": "presses a shortcut in",
        "select": "chooses in",
        "thinking": "is thinking",
    },
    "tr": {
        "click": "tıklıyor:",
        "type": "yazıyor:",
        "press": "tuşa basıyor:",
        "scroll": "kaydırıyor:",
        "focus": "gidiyor:",
        "open": "açıyor:",
        "menu": "menüyü açıyor:",
        "key_combo": "kısayola basıyor:",
        "select": "seçiyor:",
        "thinking": "düşünüyor",
    },
    "fi": {
        "click": "klikkaa",
        "type": "kirjoittaa kenttään",
        "press": "painaa näppäintä kohteessa",
        "scroll": "vierittää",
        "focus": "siirtyy sovellukseen",
        "open": "avaa",
        "menu": "avaa valikon",
        "key_combo": "painaa pikanäppäintä sovelluksessa",
        "select": "valitsee kohteessa",
        "thinking": "ajattelee",
    },
}
#: Steps that ripple where they land: the pointer ones. An accessibility
#: click ripples too, so the owner sees where it went.
RIPPLE_ACTIONS = frozenset({"click", "select", "menu"})


class PointerCommand(BaseModel):
    """One command of the helper, as one JSON line.

    ``move`` glides to (``x``, ``y``), rippling there when ``click``;
    ``thinking`` rocks in place; ``hide``/``reveal`` bracket a model
    screenshot; ``rest`` fades out now. ``label`` is what the pill
    beside the arrow says (empty draws none). ``number`` is a hide's
    sequence number, which the helper's answer repeats, so a late answer
    to an earlier hide is not taken for this one's.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    op: Literal["move", "thinking", "hide", "reveal", "rest", "guide"]
    x: float = 0.0
    y: float = 0.0
    click: bool = False
    #: A guide's frame size and style (task 692): ``x``/``y`` are the
    #: element frame's top-left, the arrow goes to its centre.
    width: float = 0.0
    height: float = 0.0
    style: Literal["point", "highlight"] = "point"
    label: str = Field(default="", max_length=LABEL_CHARS)
    number: int = 0


def label_of(action: str, about: str, locale: str) -> str:
    """The pill's words for one step: ``Max · <action> <target>`` in the
    owner's language, one line, at most :data:`LABEL_CHARS` characters.
    ``about`` is the target's own label, never text being typed."""
    language = locale.replace("_", "-").split("-")[0].casefold()
    does = _DOES.get(language, _DOES["en"]).get(action)
    if does is None:
        return "Max"
    line = " ".join(f"Max · {does} {about}".split()).rstrip(":")
    return line if len(line) <= LABEL_CHARS else f"{line[: LABEL_CHARS - 1]}…"


def command_for_step(
    action: str, center: tuple[float, float] | None, about: str, locale: str
) -> PointerCommand:
    """The command one ``desktop_act`` step shows as: a glide to the
    target's centre (rippling for a pointer step), or, for a step with
    no place on screen (focus, open, a shortcut), a thinking rock with
    the step's label where the arrow already is."""
    label = label_of(action, about, locale)
    if center is None or not all(math.isfinite(value) for value in center):
        return PointerCommand(op="thinking", label=label)
    return PointerCommand(
        op="move", x=center[0], y=center[1], click=action in RIPPLE_ACTIONS, label=label
    )


def guide_command(
    frame: tuple[float, float, float, float], style: Literal["point", "highlight"], label: str
) -> PointerCommand:
    """Show where an element is without touching it (task 692): the
    arrow glides to the frame's centre and the helper circles it
    (``point``) or boxes it (``highlight``) under ``label``, the
    model's own words for the owner, one line."""
    x, y, width, height = frame
    line = " ".join(label.split())
    if len(line) > LABEL_CHARS:
        line = f"{line[: LABEL_CHARS - 1]}…"
    return PointerCommand(op="guide", x=x, y=y, width=width, height=height, style=style, label=line)


def thinking_command(locale: str) -> PointerCommand:
    """Between batches, while the model decides the next step."""
    return PointerCommand(op="thinking", label=label_of("thinking", "", locale))


def rest_command() -> PointerCommand:
    """Fade out at once: stop, owner control or the run's end."""
    return PointerCommand(op="rest")


def hide_command(number: int) -> PointerCommand:
    return PointerCommand(op="hide", number=number)


def hidden_line(number: int) -> str:
    """The helper's answer to hide ``number``."""
    return f"{HIDDEN} {number}"


def read_command(line: str) -> PointerCommand | None:
    """The command a line of the helper's input holds, ``None`` for a
    line that holds none (logged, never fatal to the helper)."""
    try:
        return PointerCommand.model_validate_json(line)
    except ValidationError as error:
        _LOG.warning("pointer_command_unread", extra={"error": str(error)})
        return None


class Fades:
    """When the pointer fades (on the helper's main thread):
    :data:`IDLE_SECONDS` after its last step, which a hide and reveal
    around a capture do not put off or call off, and at once when rested.
    Each step sets a fade off for itself; one whose step is no longer
    the last is dropped."""

    def __init__(self) -> None:
        self.steps = 0
        self.shown = False

    def stepped(self) -> int:
        """A step: the pointer shows; the fade to set off is for it."""
        self.steps += 1
        self.shown = True
        return self.steps

    def revealed(self) -> int | None:
        """A reveal after a capture: the fade to set off again, for the
        last step, when the pointer shows."""
        return self.steps if self.shown else None

    def due(self, step: int) -> bool:
        """Whether the fade set off for ``step`` happens now; once it
        does, the pointer no longer shows."""
        if step != self.steps or not self.shown:
            return False
        self.shown = False
        return True


class PointerOverlay:
    """maxd's end of the helper: starts it at the first step, sends it
    the commands, ends it with maxd. Nothing it does fails a step, and
    sending never waits for an animation, so no step is slowed (the
    desktop speed budget): a command is one small line on a pipe.

    ``spawn`` is injectable for tests; the default starts the helper as
    maxd's child with this same interpreter, so MaxAgent launches
    nothing new and the privacy grants stay where they are.
    """

    def __init__(
        self,
        enabled: bool = True,
        locale: Callable[[], str] = lambda: "en",
        spawn: Callable[[], asyncio.subprocess.Process] | None = None,
    ) -> None:
        self._enabled = enabled
        self._locale = locale
        self._spawn = spawn
        self._process: asyncio.subprocess.Process | None = None
        self._sending = asyncio.Lock()
        self._hides = 0
        self._warned = False
        # Captures under way that took the pointer off the screen: it
        # comes back once the last of them ends, so one ending first
        # does not put it back over another still being taken.
        self._capturing = 0
        self._escape: EscapeStop | None = None

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def locale(self) -> str:
        return self._locale()

    def _warn_once(self, error: Exception) -> None:
        if not self._warned:
            self._warned = True
            _LOG.warning(
                "pointer_helper_unavailable",
                extra={"error": type(error).__name__},
            )

    async def _running(self) -> asyncio.subprocess.Process:
        if self._process is None or self._process.returncode is not None:
            if self._spawn is not None:
                started = self._spawn()
            else:
                started = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    "maxd.desktop.pointer_helper",
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                )
            self._process = started
            self._warned = False
            if self._capturing > 0 and started.stdin is not None:
                # Started while a capture holds the pointer off screen:
                # the new helper begins hidden; the capture's end
                # reveals it.
                started.stdin.write((hide_command(0).model_dump_json() + "\n").encode())
        return self._process

    async def _send(
        self, command: PointerCommand, start: bool
    ) -> asyncio.subprocess.Process | None:
        """Hand ``command`` to the helper, starting it when ``start``;
        the helper it went to, or ``None`` when there is no pointer."""
        if not self._enabled:
            return None
        process = self._process
        if not start and (process is None or process.returncode is not None):
            return None
        try:
            process = await self._running()
            if process.stdin is None:
                raise OSError("the helper has no input")
            process.stdin.write((command.model_dump_json() + "\n").encode())
            # Never let a wedged helper slow a step (speed budget): a
            # command that cannot enter the pipe promptly costs the
            # pointer, not the step.
            async with asyncio.timeout(_SEND_WITHIN_SECONDS):
                await process.stdin.drain()
        except (OSError, ConnectionError, TimeoutError) as error:
            self._warn_once(error)
            if process is not None and process.returncode is None:
                process.kill()
            self._process = None
            return None
        return process

    async def show(self, command: PointerCommand) -> None:
        """Show one step (a ``move`` or ``thinking`` command)."""
        async with self._sending:
            process = await self._send(command, start=True)
            bound = bound_input()
            if self._escape is not None and (bound is None or self._escape is not bound[0]):
                self._escape.pointer(None)
            self._escape = bound[0] if bound is not None else None
            if bound is not None:
                stop, run_id = bound

                def visible_owner() -> str | None:
                    if process is self._process and process is not None and not self._capturing:
                        return run_id if process.returncode is None else None
                    return None

                stop.pointer(visible_owner if process is not None else None)

    async def rest(self) -> None:
        """Fade out at once: the run stopped, ended, or the owner took
        control. Never starts the helper just to fade it."""
        async with self._sending:
            if self._escape is not None:
                self._escape.pointer(None)
            await self._send(rest_command(), start=False)

    @contextlib.asynccontextmanager
    async def hidden(self) -> AsyncGenerator[None]:
        """The pointer off screen while the block runs, for a screenshot
        the model is shown: the helper is asked to hide it and the block
        starts once it says it did (:data:`HIDE_WITHIN_SECONDS` at
        most), and it comes back once the last capture under way ends.
        The owner's live view does not use this, so the pointer stays
        visible there."""
        counted = False
        try:
            async with self._sending:
                self._capturing += 1
                counted = True
                if self._capturing == 1:
                    if self._escape is not None:
                        self._escape.pointer_changed()
                    await self._hide_now()
            yield
        finally:
            if counted:
                self._capturing -= 1
                if self._capturing == 0:
                    async with self._sending:
                        if self._capturing == 0:
                            await self._send(PointerCommand(op="reveal"), start=False)
                            if self._escape is not None:
                                self._escape.pointer_changed()

    async def _hide_now(self) -> None:
        self._hides += 1
        wanted = hidden_line(self._hides)
        process = await self._send(hide_command(self._hides), start=False)
        if process is None or process.stdout is None:
            return
        try:
            async with asyncio.timeout(HIDE_WITHIN_SECONDS):
                while (line := await process.stdout.readline()) and (
                    line.decode("utf-8", "replace").strip() != wanted
                ):
                    pass
        except TimeoutError:
            _LOG.warning("pointer_not_hidden_in_time", extra={"waited_s": HIDE_WITHIN_SECONDS})
            self._enabled = False
            process.kill()
            await process.wait()
            self._process = None

    async def aclose(self) -> None:
        """End the helper with maxd: its input closes and it stops."""
        if self._escape is not None:
            self._escape.pointer(None)
        process, self._process = self._process, None
        if process is None or process.returncode is not None:
            return
        if process.stdin is not None:
            process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), _STOP_SECONDS)
        except TimeoutError:
            process.kill()
            await process.wait()
