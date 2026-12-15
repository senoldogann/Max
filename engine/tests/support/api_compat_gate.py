"""The gate's verdict on classified differences (task 365).

Split from tests/integration/test_api_compat_gate.py (task 526) so the
guarded-route plants in their own file fail the same way the gate does.
"""

from support.api_compat import Difference


def failures(differences: list[Difference], baseline_api: int, head_api: int | None) -> list[str]:
    """Every gate failure: unclassified always, breaking without a bump."""
    found = [
        "unclassified difference, which cannot be accepted in "
        "accepted-breaking-changes.md; extend the classifier with a rule "
        f"and a test: {item.line()}"
        for item in differences
        if item.verdict == "unclassified"
    ]
    breaking = [item for item in differences if item.verdict == "breaking"]
    if breaking and (head_api is None or head_api <= baseline_api):
        found += [
            "breaking difference without an API version bump past "
            f"{baseline_api} (HEAD reports {head_api}): {item.line()}"
            for item in breaking
        ]
    return found
