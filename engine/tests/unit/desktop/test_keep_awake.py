"""Unit tests: keep-awake holds only while a run is active (task 250)."""

import logging
from concurrent.futures import ThreadPoolExecutor

import pytest

from maxd.desktop.keep_awake import KeepAwake, KeepAwakeAction, decide


class _Assertion:
    """A recording power assertion with scripted IOReturn codes."""

    def __init__(self, take_codes: list[int], release_codes: list[int]) -> None:
        self.calls: list[str] = []
        self._take_codes = take_codes
        self._release_codes = release_codes

    def take(self) -> int:
        self.calls.append("take")
        return self._take_codes.pop(0) if self._take_codes else 0

    def release(self) -> int:
        self.calls.append("release")
        return self._release_codes.pop(0) if self._release_codes else 0


def _keep_awake(assertion: _Assertion) -> KeepAwake:
    return KeepAwake(assertion, None)


@pytest.mark.parametrize(
    ("before", "after", "action"),
    [
        (0, 1, KeepAwakeAction.TAKE),
        (0, 2, KeepAwakeAction.TAKE),
        (1, 2, KeepAwakeAction.NONE),
        (2, 3, KeepAwakeAction.NONE),
        (2, 1, KeepAwakeAction.NONE),
        (1, 0, KeepAwakeAction.RELEASE),
        (0, 0, KeepAwakeAction.NONE),
    ],
)
def test_decide(before: int, after: int, action: KeepAwakeAction) -> None:
    assert decide(before, after) is action


def test_decide_rejects_negative_counts() -> None:
    with pytest.raises(ValueError, match="negative"):
        decide(-1, 0)
    with pytest.raises(ValueError, match="negative"):
        decide(0, -1)


def test_first_run_takes_and_last_run_releases() -> None:
    assertion = _Assertion([], [])
    keep_awake = _keep_awake(assertion)
    keep_awake.run_started()
    keep_awake.run_started()
    assert assertion.calls == ["take"]
    keep_awake.run_ended()
    assert assertion.calls == ["take"]
    keep_awake.run_ended()
    assert assertion.calls == ["take", "release"]
    # The next run takes it again.
    keep_awake.run_started()
    keep_awake.run_ended()
    assert assertion.calls == ["take", "release", "take", "release"]


def test_a_failed_take_logs_the_ioreturn_and_the_next_run_retries(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assertion = _Assertion([0xE00002C7], [])
    keep_awake = _keep_awake(assertion)
    with caplog.at_level(logging.WARNING, logger="maxd.desktop.keep_awake"):
        keep_awake.run_started()
    assert "keep_awake_take_failed" in caplog.text
    # Nothing is held, so ending the run releases nothing.
    keep_awake.run_ended()
    assert assertion.calls == ["take"]
    keep_awake.run_started()
    keep_awake.run_ended()
    assert assertion.calls == ["take", "take", "release"]


def test_a_failed_release_logs_and_close_retries(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assertion = _Assertion([], [0xE00002C7])
    keep_awake = _keep_awake(assertion)
    keep_awake.run_started()
    with caplog.at_level(logging.WARNING, logger="maxd.desktop.keep_awake"):
        keep_awake.run_ended()
    assert "keep_awake_release_failed" in caplog.text
    keep_awake.close()
    assert assertion.calls == ["take", "release", "release"]


def test_an_adapter_error_logs_and_the_run_goes_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _Broken:
        def take(self) -> int:
            raise OSError("IOKit is missing")

        def release(self) -> int:
            raise OSError("IOKit is missing")

    keep_awake = KeepAwake(_Broken(), None)
    with caplog.at_level(logging.WARNING, logger="maxd.desktop.keep_awake"):
        keep_awake.run_started()
        keep_awake.run_ended()
        keep_awake.close()
    assert "keep_awake_take_failed" in caplog.text


def test_a_programming_error_in_the_adapter_propagates() -> None:
    """Only OSError is caught; a bug must not become a quiet warning.

    Found in review of patch 250 on a real Mac: ``ref.value`` on the plain
    int ctypes returns raised AttributeError, and a catch-all logged it
    away while the assertion was never held.
    """

    class _Buggy:
        def take(self) -> int:
            raise AttributeError("value")

        def release(self) -> int:
            raise TypeError("value")

    keep_awake = KeepAwake(_Buggy(), None)
    with pytest.raises(AttributeError, match="value"):
        keep_awake.run_started()

    class _BuggyRelease:
        def take(self) -> int:
            return 0

        def release(self) -> int:
            raise TypeError("value")

    releasing = KeepAwake(_BuggyRelease(), None)
    releasing.run_started()
    with pytest.raises(TypeError, match="value"):
        releasing.run_ended()


def test_close_releases_while_runs_are_active_and_ignores_late_ends() -> None:
    assertion = _Assertion([], [])
    keep_awake = _keep_awake(assertion)
    keep_awake.run_started()
    keep_awake.run_started()
    keep_awake.close()
    assert assertion.calls == ["take", "release"]
    keep_awake.run_ended()
    keep_awake.run_started()
    keep_awake.close()
    assert assertion.calls == ["take", "release"]


def test_an_unbalanced_end_logs_and_holds_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assertion = _Assertion([], [])
    keep_awake = _keep_awake(assertion)
    with caplog.at_level(logging.WARNING, logger="maxd.desktop.keep_awake"):
        keep_awake.run_ended()
    assert "keep_awake_unbalanced_end" in caplog.text
    assert assertion.calls == []


def test_calls_run_in_order_on_the_worker() -> None:
    assertion = _Assertion([], [])
    executor = ThreadPoolExecutor(max_workers=1)
    keep_awake = KeepAwake(assertion, executor)
    keep_awake.run_started()
    keep_awake.run_ended()
    keep_awake.run_started()
    keep_awake.flush()
    assert assertion.calls == ["take", "release", "take"]
    keep_awake.close()
    assert assertion.calls == ["take", "release", "take", "release"]
