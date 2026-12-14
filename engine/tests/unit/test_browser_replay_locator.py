"""A saved browser action needs a stable, unambiguous element (Task 550)."""

from maxd.browser.replay_locator import locator_at, resolve_locator

_SOURCE = """\
- main:
  - region "Billing":
    - generic:
      - button "Open" [ref=e1]
  - region "Shipping":
    - button "Open" [ref=e2]
"""


def test_uses_role_name_and_semantic_ancestors_not_ref() -> None:
    target = locator_at(_SOURCE, "e2")
    assert target is not None
    newer = _SOURCE.replace("[ref=e2]", "[ref=e42]").replace(
        "    - generic:\n      - button", "    - button"
    )
    assert resolve_locator(newer, target) == "e42"
    assert resolve_locator(newer.replace('"Shipping"', '"Returns"'), target) is None
    assert (
        resolve_locator(newer.replace('button "Open" [ref=e42]', 'link "Open" [ref=e42]'), target)
        is None
    )


def test_rejects_duplicate_targets_instead_of_guessing_by_order() -> None:
    duplicated = _SOURCE + '    - button "Open" [ref=e3]\n'
    assert locator_at(duplicated, "e2") is None
    target = locator_at(_SOURCE, "e2")
    assert target is not None
    assert resolve_locator(duplicated, target) is None


def test_rejects_duplicate_ref_and_nested_frame() -> None:
    assert locator_at(_SOURCE.replace("e1", "e2"), "e2") is None
    framed = '- iframe [ref=e9]:\n  - button "Open" [ref=e2]\n'
    assert locator_at(framed, "e2") is None
