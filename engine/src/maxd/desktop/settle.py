"""Wait after a desktop step until the app's accessibility tree stops changing.

The digest is a pure function of the read tree; the wait loop takes its
clock, sleep and read as arguments, so both are tested without a Mac.
"""

from collections.abc import Callable
from hashlib import sha256

from maxd.desktop.view import AxNode

#: Two equal digests this far apart mean the window has settled.
SETTLE_INTERVAL_SECONDS = 0.15
#: The longest a step waits for its window to settle.
SETTLE_CAP_SECONDS = 2.0


def _shape(node: AxNode) -> str:
    """What a node looks like, without its key: a fresh read gives new keys."""
    frame = node.frame
    place = "" if frame is None else f"{frame.x:g},{frame.y:g},{frame.width:g},{frame.height:g}"
    fields = (
        node.role,
        node.subrole,
        node.title,
        node.description,
        repr(node.value),
        str(node.enabled),
        str(node.focused),
        place,
    )
    inner = ",".join(_shape(child) for child in node.children)
    return "\x1f".join(fields) + f"[{inner}]"


def tree_digest(node: AxNode) -> str:
    """A digest of everything a look would show of ``node`` and its subtree."""
    return sha256(_shape(node).encode("utf-8", "surrogatepass")).hexdigest()


def wait_until_settled(
    read: Callable[[], str],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    interval: float,
    cap: float,
) -> bool:
    """Read until two digests ``interval`` apart are equal; False once ``cap`` runs out."""
    deadline = clock() + cap
    previous = read()
    while clock() + interval <= deadline:
        sleep(interval)
        current = read()
        if current == previous:
            return True
        previous = current
    return False
