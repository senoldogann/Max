"""The pure policy rules: every category, choice and approval mode."""

from maxd.schedules.models import ApprovalMode
from maxd.store.policy import (
    CATEGORIES,
    CHOICES,
    CategoryId,
    Choice,
    EffectiveResult,
    effective_result,
    is_loosening,
)

_MODES: tuple[ApprovalMode, ...] = ("ask_risky", "full_auto")
# Inherit under Ask Risky asks only for these five; Full Auto allows all.
_INHERIT_ASK_RISKY: dict[CategoryId, EffectiveResult] = {
    "web_browsing": "allow",
    "desktop_control": "allow",
    "memory": "allow",
    "payment": "ask",
    "send": "ask",
    "delete": "ask",
    "system_settings": "ask",
    "run_commands": "ask",
}


def _expected(category: CategoryId, choice: Choice, mode: ApprovalMode) -> EffectiveResult:
    if choice != "inherit":
        return choice
    return _INHERIT_ASK_RISKY[category] if mode == "ask_risky" else "allow"


def test_effective_result_covers_the_whole_table() -> None:
    checked = 0
    for category in CATEGORIES:
        for choice in CHOICES:
            for mode in _MODES:
                assert effective_result(category, choice, mode) == _expected(
                    category, choice, mode
                ), (category, choice, mode)
                checked += 1
    assert checked == 8 * 4 * 2


def test_explicit_ask_and_block_win_in_full_auto() -> None:
    for category in CATEGORIES:
        assert effective_result(category, "ask", "full_auto") == "ask"
        assert effective_result(category, "block", "full_auto") == "block"


def test_loosening_compares_both_modes() -> None:
    # Ask -> Inherit keeps Ask Risky asking for payment but frees Full Auto.
    assert is_loosening("payment", "ask", "inherit")
    assert is_loosening("delete", "inherit", "allow")
    assert is_loosening("send", "block", "ask")
    assert is_loosening("memory", "ask", "allow")
    # Tightening and equal-effect changes are not loosening.
    assert not is_loosening("payment", "inherit", "ask")
    assert not is_loosening("web_browsing", "allow", "inherit")
    assert not is_loosening("memory", "inherit", "allow")
    assert not is_loosening("desktop_control", "ask", "block")
    assert not is_loosening("send", "block", "block")


def test_an_invalid_stored_choice_blocks_and_only_block_repairs_it() -> None:
    for category in CATEGORIES:
        for mode in _MODES:
            assert effective_result(category, "invalid", mode) == "block"
        assert is_loosening(category, "invalid", "ask")
        assert not is_loosening(category, "invalid", "block")
