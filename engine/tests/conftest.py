"""Engine test hooks."""

from collections.abc import Generator
from pathlib import Path

import pytest

from maxd.browser.profile import holder
from support.api_compat_baseline import header_line
from support.logging_state import restore_logging_state, snapshot_logging

#: The executable tests stand in for Chrome with (task 715): a test
#: names its own pid in a ``SingletonLock`` to say Chrome holds the
#: profile, and the holder now checks that pid is a Chrome process.
CHROME_EXECUTABLE = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def pytest_report_header() -> str:
    """Name the contract gate baseline at the top of every run
    (task 365, round-4 finding 1): pytest prints the header
    without -q, green or red, where a passing gate test's print
    output never reached the CI log."""
    return header_line()


@pytest.fixture(autouse=True)
def lock_holder_is_chrome(monkeypatch: pytest.MonkeyPatch) -> None:
    def chrome_executable(pid: int) -> str:
        return CHROME_EXECUTABLE

    monkeypatch.setattr(holder, "_process_executable", chrome_executable, raising=False)


@pytest.fixture(autouse=True)
def restore_logging() -> Generator[None]:
    """Undo a test's logging changes before the next test in this worker.

    See ``support.logging_state`` for the leak this stops (task 825).
    """
    saved = snapshot_logging()
    yield
    restore_logging_state(saved)


@pytest.fixture(autouse=True)
def test_log_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the engine's logs, including diagnostics, out of the owner's home (task 837).

    ``maxd`` resolves ``MAX_LOG_DIR`` at startup; without this fixture a test
    that starts it inherits the production default, ``~/Library/Logs/Max``,
    and its diagnostics lines pollute the owner's file.
    """
    monkeypatch.setenv("MAX_LOG_DIR", str(tmp_path))
