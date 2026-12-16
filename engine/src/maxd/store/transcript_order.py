"""The order a chat's messages show in, shared by the list and the cut.

A linked turn (an owner message with its run's reply, and any message
steered into that run) stays together, turns ordered by their owner
message's row. An unlinked message, such as a routed Mail reply notice
(task 612) or a legacy row, has no turn: it sits among the turns by its
own creation time (task 735), where it used to sit above all of them.
"""

from collections.abc import Callable, Mapping, Sequence

#: A row's creation time and wire id, the tie-break for one instant.
type Stamp = tuple[str, str]

#: A linked row's place: its owner message's row, then its slot in the
#: turn (owner 0, steered 1, reply 2); ``None`` for an unlinked row.
type Link = tuple[int, int] | None


def interleave[T](
    rows: Sequence[T],
    link: Callable[[T], Link],
    stamp: Callable[[T], Stamp],
    owner_stamps: Mapping[int, Stamp],
) -> list[T]:
    """Turns by owner row, each unlinked row before the first turn whose
    owner message is newer than it; ``rows`` come in creation order."""
    placed = [(row, link(row)) for row in rows]
    linked = sorted(
        ((row, place) for row, place in placed if place is not None), key=lambda pair: pair[1]
    )
    unlinked = sorted((row for row, place in placed if place is None), key=stamp)
    ordered: list[T] = []
    waiting = 0
    current: int | None = None
    for row, (owner, _) in linked:
        if owner != current:
            current = owner
            while waiting < len(unlinked) and stamp(unlinked[waiting]) <= owner_stamps[owner]:
                ordered.append(unlinked[waiting])
                waiting += 1
        ordered.append(row)
    ordered.extend(unlinked[waiting:])
    return ordered
