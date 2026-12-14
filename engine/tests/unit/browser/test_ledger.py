"""The tab ledger (task 559, ported from Dot's ledger): a crashed process's
tabs are taken by the next one, and no others.

A crash is simulated by writing a dead process's entry into the ledger in a
temp directory, exactly as that process left it when it did not end cleanly.
"""

import json
import os
from pathlib import Path

from maxd.browser.driver import ledger


def _dead_pid() -> int:
    """A pid no process holds: a child that already ended."""
    pid = os.fork()
    if pid == 0:  # pragma: no cover - the child ends at once
        os._exit(0)
    os.waitpid(pid, 0)
    return pid


def test_a_crashed_process_tabs_are_taken_and_no_others(tmp_path: Path) -> None:
    path = ledger.ledger_path(tmp_path)
    dead = _dead_pid()
    path.write_text(json.dumps({str(dead): ["tab-a", "tab-b"], str(os.getpid()): ["tab-mine"]}))
    assert ledger.take_left(path) == frozenset({"tab-a", "tab-b"})
    # Taken out: a second start closes nothing more, and this process's own
    # entry is untouched.
    assert ledger.take_left(path) == frozenset()
    assert json.loads(path.read_text()) == {str(os.getpid()): ["tab-mine"]}


def test_a_live_process_tabs_are_left_alone(tmp_path: Path) -> None:
    path = ledger.ledger_path(tmp_path)
    path.write_text(json.dumps({str(os.getpid()): ["tab-mine"], "1": ["tab-init"]}))
    assert ledger.take_left(path) == frozenset()


def test_record_then_clean_end_leaves_nothing_to_close(tmp_path: Path) -> None:
    path = ledger.ledger_path(tmp_path)
    ledger.record(path, frozenset({"tab-1", "tab-2"}))
    assert json.loads(path.read_text()) == {str(os.getpid()): ["tab-1", "tab-2"]}
    # A clean shutdown records no tabs; the next process closes nothing.
    ledger.record(path, frozenset())
    assert json.loads(path.read_text()) == {}
    assert ledger.take_left(path) == frozenset()


def test_an_unreadable_ledger_names_no_tab(tmp_path: Path) -> None:
    path = ledger.ledger_path(tmp_path)
    path.write_text("not json")
    assert ledger.take_left(path) == frozenset()
    # And it is written anew by the next record.
    ledger.record(path, frozenset({"tab-1"}))
    assert json.loads(path.read_text()) == {str(os.getpid()): ["tab-1"]}


def test_the_ledger_is_never_read_through_a_link(tmp_path: Path) -> None:
    path = ledger.ledger_path(tmp_path)
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text(json.dumps({str(_dead_pid()): ["tab-secret"]}))
    path.symlink_to(elsewhere)
    assert ledger.take_left(path) == frozenset()
    ledger.record(path, frozenset({"tab-1"}))
    # The link target was never written; the ledger is a file of its own.
    assert json.loads(elsewhere.read_text()) != {str(os.getpid()): ["tab-1"]}
    assert not path.is_symlink()
