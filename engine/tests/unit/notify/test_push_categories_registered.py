"""Every push category maxd emits is one the iPhone app registers."""

import re
from pathlib import Path

from maxd.notify.payloads import (
    APPROVAL_CATEGORY,
    APPROVAL_DENY_ONLY_CATEGORY,
    APPROVAL_OPEN_CATEGORY,
    BLOCKED_CATEGORY,
    FINISHED_CATEGORY,
)

_REGISTRAR = Path(__file__).resolve().parents[4] / "apps" / "ios" / "Push" / "PushRegistrar.swift"


def _registered_ids() -> set[str]:
    """The string ids PushRegistrar declares and returns from ``categories()``."""
    source = _REGISTRAR.read_text(encoding="utf-8")
    ids = dict(re.findall(r'static let (\w+) = "([A-Z_]+)"', source))
    body = source[source.index("private static func categories()") :]
    returned = re.search(r"return \[([^\]]*)\]", body)
    assert returned is not None
    names = {name.strip() for name in returned.group(1).split(",")}
    built = dict(re.findall(r"let (\w+) = UNNotificationCategory\(\s*identifier: (\w+)", body))
    return {ids[built[name]] for name in names if name in built and built[name] in ids}


def test_every_category_maxd_pushes_is_registered_by_the_iphone() -> None:
    """Found in review-498-r1: maxd sent APPROVAL_DENY_ONLY but no app
    registered it, so such a push showed no Deny on any iPhone."""
    emitted = {
        APPROVAL_CATEGORY,
        APPROVAL_DENY_ONLY_CATEGORY,
        APPROVAL_OPEN_CATEGORY,
        FINISHED_CATEGORY,
        BLOCKED_CATEGORY,
    }
    assert emitted <= _registered_ids()
