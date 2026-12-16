"""Task 694: create a real passive Esc tap on an isolated granted Mac."""

import os
import sys
import threading
from concurrent.futures import Future

import pytest

from maxd.desktop.stop_tap import Readiness, mac_escape_tap
from support.waits import HANG_GUARD_SECONDS

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires Core Graphics"),
    pytest.mark.skipif(os.environ.get("MAX_TEST_ESC_TAP") != "1", reason="isolated Mac only"),
]


def test_can_mount_a_disarmed_listen_only_tap_without_prompting() -> None:
    result: Future[Readiness] = Future()

    def mount() -> None:
        try:
            with mac_escape_tap(lambda: pytest.fail("the tap is disarmed")) as tap:
                ready = tap.readiness
                if ready == "ready":
                    assert tap.port is not None
            assert tap.port is None
            result.set_result(ready)
        except BaseException as error:
            result.set_exception(error)

    worker = threading.Thread(target=mount, daemon=True)
    worker.start()
    ready = result.result(timeout=HANG_GUARD_SECONDS)
    if ready == "needs_input_monitoring":
        pytest.skip("the isolated test process has no Input Monitoring grant")
    assert ready == "ready"


def test_borrowed_tap_mounts_disarmed_without_posting_input() -> None:
    quartz = pytest.importorskip("Quartz")
    from maxd.desktop.stop_tap import mac_borrowed_tap

    if not quartz.CGPreflightListenEventAccess():
        pytest.skip("the isolated test process has no Input Monitoring grant")
    with mac_borrowed_tap() as tap:
        assert tap.port is not None
        assert not quartz.CGEventTapIsEnabled(tap.port)
        assert tap.arm(lambda _: None, lambda: True)
        assert quartz.CGEventTapIsEnabled(tap.port)
        tap.arm(None, None)
        assert not quartz.CGEventTapIsEnabled(tap.port)
