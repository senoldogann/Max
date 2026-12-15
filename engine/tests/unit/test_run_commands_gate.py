"""The run_commands category under each approval mode and taint (task 320).

No tool resolves to run_commands yet (the shell comes in task 321), so the
gate's rule is checked on the pure function it applies to every category.
"""

import pytest

from maxd.schedules.models import ApprovalMode
from maxd.store.policy import CATEGORIES, StoredChoice, gate_result


def test_inherit_asks_in_ask_risky_and_allows_in_full_auto() -> None:
    assert gate_result("run_commands", "inherit", "ask_risky", False) == "ask"
    assert gate_result("run_commands", "inherit", "full_auto", False) == "allow"


@pytest.mark.parametrize("mode", ["ask_risky", "full_auto"])
def test_a_tainted_conversation_asks_in_every_mode(mode: ApprovalMode) -> None:
    assert gate_result("run_commands", "inherit", mode, True) == "ask"
    # An explicit Allow cannot relax a tainted command below Ask.
    assert gate_result("run_commands", "allow", mode, True) == "ask"


@pytest.mark.parametrize("mode", ["ask_risky", "full_auto"])
def test_a_tainted_conversation_asks_before_a_delete(mode: ApprovalMode) -> None:
    """A move to the Trash an injected page asked for asks too (task 322 review, L9)."""
    assert gate_result("delete", "inherit", mode, True) == "ask"
    assert gate_result("delete", "allow", mode, True) == "ask"
    assert gate_result("delete", "allow", mode, False) == "allow"
    assert gate_result("delete", "block", mode, True) == "block"


@pytest.mark.parametrize("mode", ["ask_risky", "full_auto"])
@pytest.mark.parametrize("tainted", [False, True])
def test_block_and_corruption_still_refuse(mode: ApprovalMode, tainted: bool) -> None:
    assert gate_result("run_commands", "block", mode, tainted) == "block"
    assert gate_result("run_commands", "invalid", mode, tainted) == "block"


@pytest.mark.parametrize("choice", ["inherit", "allow", "ask", "block", "invalid"])
def test_taint_leaves_the_other_categories_to_the_policy(choice: StoredChoice) -> None:
    """Memory writes ask by tool name (maxd.agent.taint), not by category.

    ``system_settings`` is raised too (fix-312-r4 review: a desktop step
    that runs code in Terminal), but only from Allow, so it is skipped
    only for the choices that resolve to Allow. The recheck-312-r4
    verifier found that skipping it for every choice let two mutations
    pass: taint turning a Block into Ask, and an explicit Ask into Allow.
    """
    for category in CATEGORIES:
        if category in ("run_commands", "delete"):
            continue
        if category == "system_settings" and choice in {"inherit", "allow"}:
            continue
        for mode in ("ask_risky", "full_auto"):
            assert gate_result(category, choice, mode, True) == gate_result(
                category, choice, mode, False
            )
