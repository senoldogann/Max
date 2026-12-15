"""Mac check: the system focus read calls pyobjc's real AX functions.

Found by the lead running ``bench/desktop_act.py`` for task 694: every
background act failed with ``TypeError: Need 2 arguments, got 1`` because
``AXUIElementGetPid`` takes the pid out-parameter as an explicit ``None``,
and the unit stub accepted the one-argument call. Needs no privacy grant:
an application element for this process answers its pid without one.
"""

import os
import sys
from importlib import import_module
from types import ModuleType
from typing import cast

import pytest

from maxd.desktop.ax import AX
from maxd.desktop.front import system_focus

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires macOS ApplicationServices"),
]


class _FocusedOnThisProcess:
    """The real AX module, except that the system-wide focus reads answer
    this process's own application element, so no grant is needed."""

    def __init__(self, real: ModuleType) -> None:
        self.AXUIElementCreateSystemWide: object = real.AXUIElementCreateSystemWide
        self.AXUIElementSetMessagingTimeout: object = real.AXUIElementSetMessagingTimeout
        self.AXUIElementGetPid: object = real.AXUIElementGetPid
        create_application = real.AXUIElementCreateApplication
        self.app: object = create_application(os.getpid())

    def AXUIElementCopyAttributeValue(
        self, element: object, name: str, out: None
    ) -> tuple[int, object | None]:
        if name == "AXFocusedApplication":
            return 0, self.app
        return 0, None


def test_system_focus_reads_the_pid_through_real_pyobjc() -> None:
    ax = cast(AX, cast(object, _FocusedOnThisProcess(import_module("ApplicationServices"))))
    assert system_focus(ax) == (os.getpid(), None)
