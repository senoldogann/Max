"""A device's authorization status, decided in one place (task 520).

Two nullable columns of the ``devices`` table and the clock carry a
device's lifecycle: ``pending_until`` (epoch seconds) and ``revoked_at``.

| pending_until | revoked_at | status |
|---|---|---|
| NULL | NULL | active (the local Mac or an approved phone) |
| > now | NULL | waiting for the owner on the Mac |
| <= now | NULL | expired, not reaped yet |
| any | set | revoked |

Every reader that classifies a device uses this module: ``device_status``
where a clock is at hand, ``is_active`` where none is needed, and
``ACTIVE_SQL`` inside a query. The three store transitions (``expire``,
``pending``, ``decide`` in ``store/tokens.py``) keep their deadline
comparison in SQL, each inside its own statement; the tests pin them to
``device_status`` at the boundary.
"""

from typing import Final, Literal

#: The SQL twin of ``is_active``. It carries its own parentheses because it
#: is always appended after other ``AND`` terms; it is a module constant, so
#: interpolating it into SQL text never carries a value.
ACTIVE_SQL: Final = "(revoked_at IS NULL AND pending_until IS NULL)"

type DeviceStatus = Literal["active", "waiting", "expired", "revoked"]


def is_active(pending_until: float | None, revoked_at: str | None) -> bool:
    """Whether a device may authenticate. No clock: an active row is active at any time.

    The Python twin of ACTIVE_SQL; a test holds both to one literal table.
    """
    return revoked_at is None and pending_until is None


def device_status(pending_until: float | None, revoked_at: str | None, now: float) -> DeviceStatus:
    """A device's status at ``now`` (epoch seconds). A deadline equal to now is expired."""
    if is_active(pending_until, revoked_at):
        return "active"
    # Not active with no deadline can only be a revoked row; the second test
    # narrows the type and keeps the impossible case refused.
    if revoked_at is not None or pending_until is None:
        return "revoked"
    return "waiting" if pending_until > now else "expired"
