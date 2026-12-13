"""Mac integration: the assertion shows in ``pmset -g assertions`` (task 250).

Runs on a Mac session; skips elsewhere. No grants are needed: any process
may hold a power assertion.
"""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from maxd.desktop.keep_awake import ASSERTION_NAME, KeepAwake, MacPowerAssertion

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires macOS"),
]


def _assertions() -> str:
    found = subprocess.run(
        ["pmset", "-g", "assertions"], capture_output=True, text=True, timeout=10, check=True
    )
    return found.stdout


@pytest.mark.skipif(
    sys.platform == "darwin" and ASSERTION_NAME in _assertions(),
    reason="a Max run already holds the keep-awake assertion",
)
def test_the_assertion_is_listed_under_our_pid_and_then_gone() -> None:
    assertion = MacPowerAssertion()
    assert assertion.take() == 0
    try:
        listed = _assertions()
        assert ASSERTION_NAME in listed
        assert "PreventUserIdleSystemSleep" in listed
        assert f"pid {os.getpid()}" in listed
    finally:
        assert assertion.release() == 0
    assert ASSERTION_NAME not in _assertions()


@pytest.mark.skipif(
    sys.platform == "darwin" and ASSERTION_NAME in _assertions(),
    reason="a Max run already holds the keep-awake assertion",
)
def test_a_run_through_keep_awake_holds_and_then_releases() -> None:
    """The launcher wiring end to end: a real executor, a real assertion.

    Found in review of patch 250: the direct adapter test alone would not
    have caught a take that failed quietly inside ``KeepAwake``.
    """
    keep_awake = KeepAwake(MacPowerAssertion(), ThreadPoolExecutor(max_workers=1))
    try:
        keep_awake.run_started()
        keep_awake.flush()
        listed = _assertions()
        assert ASSERTION_NAME in listed
        assert "PreventUserIdleSystemSleep" in listed
        assert f"pid {os.getpid()}" in listed
        keep_awake.run_ended()
        keep_awake.flush()
        assert ASSERTION_NAME not in _assertions()
    finally:
        keep_awake.close()
