"""A learned recipe does not carry a private value or silently omit a step (task 551)."""

from maxd.browser.replay_recipe import ReplayStep
from maxd.browser.teach_recording import TeachDraft, TeachIssue, TeachPhase, teach_address

_PAGE = "https://example.test/work"
_NEXT = "https://example.test/review"
_STEP = ReplayStep(action="click", target="d" * 64)


def _assert_no_recipe(draft: TeachDraft) -> None:
    assert draft.recipe is None


def test_review_only_exposes_a_recipe_after_recording_stops() -> None:
    draft = TeachDraft()
    draft.opened(_PAGE)
    draft.observed(_PAGE, _NEXT, _STEP)
    _assert_no_recipe(draft)
    draft.stop()
    assert draft.phase is TeachPhase.REVIEW
    recipe = draft.recipe
    assert recipe is not None
    assert [(b.before.url, b.after.url) for b in recipe.batches] == [(_PAGE, _NEXT)]


def test_private_or_opaque_addresses_cannot_be_kept() -> None:
    for url in (
        "https://example.test/reset/abcd",
        "https://example.test/receipt/12345",
        "https://example.test/work?address=private",
        "https://example.test/work#private",
        "https://owner:secret@example.test/work",
        "file:///Users/owner/work",
    ):
        assert teach_address(url) is None


def test_an_unsupported_interaction_invalidates_the_entire_recording() -> None:
    draft = TeachDraft()
    draft.opened(_PAGE)
    draft.observed(_PAGE, _NEXT, _STEP)
    draft.unsupported(TeachIssue.SENSITIVE)
    draft.observed(_NEXT, _PAGE, _STEP)
    draft.stop()
    assert draft.phase is TeachPhase.UNSUPPORTED
    assert draft.issue is TeachIssue.SENSITIVE
    assert draft.recipe is None


def test_cross_origin_or_unattributed_navigation_refuses_a_recipe() -> None:
    for changed in ("https://another.test/work", "https://example.test/unexpected"):
        draft = TeachDraft()
        draft.opened(_PAGE)
        draft.observed(changed, changed, _STEP)
        draft.stop()
        assert draft.phase is TeachPhase.UNSUPPORTED
        assert draft.recipe is None


def test_a_teach_session_never_saves_text_or_a_scheduled_binding() -> None:
    draft = TeachDraft()
    draft.opened(_PAGE)
    draft.observed(_PAGE, _PAGE, ReplayStep(action="type", target="e" * 64, goal_span=(0, 3)))
    draft.stop()
    assert draft.recipe is None


def test_single_fill_cannot_be_saved_even_after_an_ordinary_click() -> None:
    """review-475 D1-D2: a lesson accepts clicks only."""
    draft = TeachDraft()
    draft.opened(_PAGE)
    draft.observed(_PAGE, _PAGE, _STEP)
    draft.observed(_PAGE, _PAGE, ReplayStep(action="type", target="e" * 64))
    draft.stop()
    assert draft.recipe is None
    assert draft.phase is TeachPhase.UNSUPPORTED
    assert draft.step_count == 0
