"""Unit tests: a give-back that fails runs once and never replaces the open's failure (task 323).

Found by the PR #311 round 3 re-check: when giving the owner's front app
back raised, it ran a second time, and its error replaced the failure of
the open. Each test here fails on that code.
"""

import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from maxd.desktop.apps import AppInfo, InstalledApp
from maxd.desktop.opening import RESTORE_UNCONFIRMED_NOTE, open_resolved
from maxd.desktop.service import DesktopError

_OWNER = AppInfo(3, "Owner", "test.owner", "Owner", "/Applications/Owner.app", True)
_EDITOR = AppInfo(5, "Editor", "test.editor", "Editor", "/Applications/Editor.app", True)
_INSTALLED = InstalledApp("/Applications/Editor.app", "test.editor", "Editor", True)


class _ListFailsAfterTheFirstRead:
    """The running list answers the open's own read, then fails every read."""

    def __init__(self, failure: Exception) -> None:
        self._failure = failure
        self.reads = 0

    def running(self) -> Sequence[AppInfo]:
        self.reads += 1
        if self.reads == 1:
            return [_EDITOR]
        raise self._failure

    def installed(self, selector: str) -> Sequence[InstalledApp]:
        return []

    def launch(
        self, path: str, background: bool, bundle_id: str, sleep: Callable[[float], None]
    ) -> None:
        raise AssertionError("a running app is never launched")

    def raise_app(self, pid: int) -> None:
        return None

    def ax_frontmost(self, pid: int) -> bool:
        return False


class _EditorTookTheFront:
    """The owner's app is in front when the open starts, the editor after it."""

    def __init__(self) -> None:
        self._reads = 0

    def front_pid(self) -> int | None:
        return _EDITOR.pid

    def frontmost_app(self) -> AppInfo | None:
        self._reads += 1
        return _OWNER if self._reads == 1 else _EDITOR

    def has_window(self, pid: int) -> bool:
        return True

    def window_frame(self, pid: int) -> tuple[int, tuple[float, float, float, float]] | None:
        return None


@pytest.mark.parametrize(
    "give_back_failure",
    [OSError("lsappinfo could not start"), DesktopError("The running Mac apps could not be read.")],
    ids=["os_error", "desktop_error"],
)
def test_a_failing_give_back_runs_once_and_the_failed_open_is_still_reported(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, give_back_failure: Exception
) -> None:
    apps = _ListFailsAfterTheFirstRead(give_back_failure)

    def never_comes_forward(owner: AppInfo | None, running: AppInfo) -> str:
        raise DesktopError("test.editor could not be brought forward.")

    with caplog.at_level(logging.WARNING), pytest.raises(DesktopError) as caught:
        open_resolved(
            apps, _EditorTookTheFront(), _INSTALLED, tmp_path, never_comes_forward, 0.01, time.sleep
        )

    # The open's own failure, with the honest note about the owner's app.
    assert str(caught.value) == (
        "test.editor could not be brought forward." + RESTORE_UNCONFIRMED_NOTE
    )
    # One read for the open and one for the single give-back.
    assert apps.reads == 2
    records = [r for r in caplog.records if r.msg == "desktop_restore_errored"]
    assert len(records) == 1
    assert records[0].__dict__["bundle_id"] == "test.editor"
    assert records[0].__dict__["error_type"] == type(give_back_failure).__name__
    assert records[0].__dict__["errno"] == getattr(give_back_failure, "errno", None)


def test_a_failing_give_back_never_replaces_an_unexpected_failure(tmp_path: Path) -> None:
    apps = _ListFailsAfterTheFirstRead(OSError("lsappinfo could not start"))
    boom = RuntimeError("boom")

    def explode(owner: AppInfo | None, running: AppInfo) -> str:
        raise boom

    with pytest.raises(RuntimeError) as caught:
        open_resolved(apps, _EditorTookTheFront(), _INSTALLED, tmp_path, explode, 0.01, time.sleep)

    assert caught.value is boom
    assert apps.reads == 2
