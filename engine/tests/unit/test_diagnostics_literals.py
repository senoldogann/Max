"""The sink's end states against the run writer's: a new value must not slip past.

The sink takes the engine's ``ErrorCode`` and ``ApprovalCategory`` themselves,
so a new code or category reaches it as a type error. ``FinalStatus`` is the
one type the sink names itself, because a run's end state is its own
vocabulary; these tests keep it equal to what the writer can actually write.
"""

from typing import cast, get_args

from maxd.diagnostics.lines import FinalStatus
from maxd.diagnostics.run_lines import run_finalized
from maxd.providers.base import Done, Error, ErrorCode

STATUSES = set(cast("tuple[str, ...]", get_args(FinalStatus.__value__)))
"""The sink's end states as values: a ``type`` alias keeps them in ``__value__``."""


def _produced() -> set[str]:
    produced = {run_finalized("run-1", Done(), 0.0).status}
    produced |= {
        run_finalized("run-1", Error(code, ""), 0.0).status for code in get_args(ErrorCode)
    }
    return produced


def test_every_final_status_is_one_the_writer_produces() -> None:
    assert _produced() == STATUSES


def test_the_two_mapped_codes_keep_their_own_end_state() -> None:
    assert run_finalized("run-1", Error("timed_out", ""), 0.0).status == "timed_out"
    assert run_finalized("run-1", Error("interrupted", ""), 0.0).status == "cancelled"
    assert run_finalized("run-1", Error("quota", ""), 0.0).status == "failed"
