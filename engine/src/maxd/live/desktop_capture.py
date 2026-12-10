"""Platform-neutral interface to the Mac desktop capture adapter."""

import sys
from collections.abc import Callable
from typing import Literal, Protocol

from maxd.live.desktop_frames import DesktopPicture

type DesktopLiveCode = Literal[
    "screen_recording_required", "desktop_locked", "display_asleep", "desktop_unavailable"
]


class DesktopLiveError(RuntimeError):
    def __init__(self, code: DesktopLiveCode, message: str) -> None:
        super().__init__(message)
        self.code = code


class DesktopCapture(Protocol):
    def request_key(self) -> None: ...
    def close(self) -> None: ...


type StartDesktop = Callable[
    [tuple[int, int], Callable[[DesktopPicture], None], Callable[[DesktopLiveError], None]],
    DesktopCapture,
]


def start_desktop(
    maximum: tuple[int, int],
    deliver: Callable[[DesktopPicture], None],
    failed: Callable[[DesktopLiveError], None],
) -> DesktopCapture:
    if sys.platform != "darwin":
        raise DesktopLiveError("desktop_unavailable", "Desktop live view requires a Mac display.")
    try:
        # Frameworks and TCC are not touched before an authenticated viewer asks.
        from maxd.live.desktop_native import open_desktop

        return open_desktop(maximum, deliver, failed)
    except ImportError:
        raise DesktopLiveError("desktop_unavailable", "Screen capture is not installed.") from None
