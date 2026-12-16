"""Pure: which filled snapshot fields are secret, from their DOM facts (task 843).

Split out of ``read.py`` with no behaviour change: the driver still
collects the facts in one evaluate per snapshot, and this module only
checks their shape and joins them back to the snapshot lines, failing
closed whenever a field cannot be matched.
"""

from collections.abc import Sequence
from typing import TypedDict, cast

from maxd.browser.driver.secret_fields import FieldFacts, is_secret_field
from maxd.browser.snapshot import SnapshotLine


class SnapshotFieldFacts(TypedDict):
    tag: str
    type: str
    autocomplete: str
    x: int
    y: int
    width: int
    height: int


def _is_secret_field_facts(line: SnapshotLine, facts: SnapshotFieldFacts) -> bool:
    """Whether a filled field is secret in the view.

    One rule with the typing guard: the DOM facts plus the snapshot
    line's role and accessible name go to ``is_secret_field``, so a
    plain text field named "Şifre" hides its value here exactly as
    typing into it is refused (task 359). The cc-* autocomplete tokens
    are this view's own extra, kept out of the shared rule on purpose:
    card fields are the vault's payment path, and the shared rule
    refusing to type into them would change that path's semantics,
    while hiding a card value the owner typed only loses information.
    """
    tokens = facts["autocomplete"].split()
    if any(token.startswith("cc-") for token in tokens):
        return True
    return is_secret_field(
        FieldFacts(
            tag=facts["tag"],
            input_type=facts["type"],
            autocomplete=facts["autocomplete"],
            role=line.role,
            name=line.name,
        )
    )


def checked_snapshot_facts(raw: object) -> list[SnapshotFieldFacts] | None:
    """The evaluate result as typed field facts, or ``None`` when its shape is wrong."""
    if not isinstance(raw, list):
        return None
    facts: list[SnapshotFieldFacts] = []
    for item in cast(list[object], raw):
        if not isinstance(item, dict):
            return None
        fields = cast(dict[str, object], item)
        tag, type_, autocomplete = fields.get("tag"), fields.get("type"), fields.get("autocomplete")
        if (
            not isinstance(tag, str)
            or not isinstance(type_, str)
            or not isinstance(autocomplete, str)
        ):
            return None
        box: list[int] = []
        for key in ("x", "y", "width", "height"):
            value = fields.get(key)
            if isinstance(value, bool) or not isinstance(value, int | float):
                return None
            box.append(int(value))
        facts.append(
            {
                "tag": tag,
                "type": type_,
                "autocomplete": autocomplete,
                "x": box[0],
                "y": box[1],
                "width": box[2],
                "height": box[3],
            }
        )
    return facts


def match_secret_refs(
    filled: Sequence[SnapshotLine], facts: list[SnapshotFieldFacts]
) -> frozenset[str]:
    """The refs of the filled fields the facts mark secret.

    A field whose facts cannot be read — no readable field at its
    box, or two fields sharing it — is secret: hiding a value that
    is not one only loses information, while showing a secret leaks
    it. A box shared by two filled fields is ambiguous the same way,
    so both are secret.
    """
    by_box: dict[tuple[int, int, int, int], list[SnapshotFieldFacts]] = {}
    for fact in facts:
        box = (fact["x"], fact["y"], fact["width"], fact["height"])
        by_box.setdefault(box, []).append(fact)
    box_counts: dict[tuple[int, int, int, int], int] = {}
    for line in filled:
        if line.box is None:
            continue
        box = (
            round(line.box.x),
            round(line.box.y),
            round(line.box.width),
            round(line.box.height),
        )
        box_counts[box] = box_counts.get(box, 0) + 1
    refs: set[str] = set()
    for line in filled:
        if line.ref is None:
            continue
        if line.box is None:
            refs.add(line.ref)
            continue
        box = (
            round(line.box.x),
            round(line.box.y),
            round(line.box.width),
            round(line.box.height),
        )
        matches = by_box.get(box, [])
        # No readable field at this box, or two fields sharing it:
        # fail closed, the value stays hidden.
        if not matches or box_counts.get(box, 0) > 1:
            refs.add(line.ref)
            continue
        if any(_is_secret_field_facts(line, match) for match in matches):
            refs.add(line.ref)
    return frozenset(refs)
