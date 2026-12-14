"""Keys beside a schema's main shape: unknown keys, format,
default and discriminator, and the keys beside a union (task 365).

Split from api_compat.py (PR #333 re-check round 4), which keeps
the walk; these rules read only the two schema objects at one
node, never recurse.
"""

from maxd.json_types import JsonObject
from support import api_compat_rules as _r
from support import api_compat_schema as _s
from support.api_compat_rules import Difference, Direction

KNOWN_KEYS = {
    "type",
    "enum",
    "properties",
    "required",
    "items",
    "anyOf",
    "oneOf",
    "additionalProperties",
    "default",
    "format",
    "discriminator",
    # Bounds have their own rule (api_compat_rules.bounds): a request's
    # length or count may widen as an additive feature arrives.
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
}


def _differs(base: JsonObject, head: JsonObject, key: str) -> bool:
    """Whether ``key`` is on one side only or holds another value.
    A key whose value is JSON ``null`` is not a missing key: read
    with ``.get`` alone, ``const: null`` compared equal to no
    ``const`` at all (task 472 review, finding 1)."""
    return (key in base) != (key in head) or base.get(key) != head.get(key)


def siblings(
    where: str, direction: Direction, base: JsonObject, head: JsonObject
) -> list[Difference]:
    """The keys no other rule owns: unknown keys, format, default,
    discriminator. Not run top-level for a one-sided union."""
    differences: list[Difference] = []
    for key in sorted((set(base) | set(head)) - KNOWN_KEYS):
        if _differs(base, head, key):
            differences += _r.both(
                "unclassified", "unclassified", f"{where}: {key} changed (unrecognised)"
            )
    differences += discriminator(where, base, head)
    if base.get("format") != head.get("format"):
        differences += _r.both("unclassified", "unclassified", f"{where}: format changed")
    if base.get("default") != head.get("default"):
        differences += _r.default_changed(where, direction)
    return differences


def beside_union(where: str, base: JsonObject, head: JsonObject) -> list[Difference]:
    """Known keys beside a union on both sides (round-2 finding 5):
    the union rule compares only the members, so a type/enum/items
    beside anyOf was silent. So was a changed oneOf beside the
    anyOf the union rule reads instead of it (round-3 finding 3)."""
    differences: list[Difference] = []
    beside = KNOWN_KEYS - {"anyOf", "oneOf", "discriminator", "format", "default"}
    for key in sorted((set(base) | set(head)) & beside):
        if _differs(base, head, key):
            differences += _r.both(
                "unclassified",
                "unclassified",
                f"{where}: {key} beside union changed (unrecognised)",
            )
    if {key for key in ("anyOf", "oneOf") if key in base} != {
        key for key in ("anyOf", "oneOf") if key in head
    }:
        differences += _r.both(
            "unclassified", "unclassified", f"{where}: union kind changed (unrecognised)"
        )
    elif "anyOf" in base and "oneOf" in base and base["oneOf"] != head["oneOf"]:
        differences += _r.both(
            "unclassified", "unclassified", f"{where}: oneOf beside union changed (unrecognised)"
        )
    return differences


def one_sided_top(
    where: str, direction: Direction, base: JsonObject, head: JsonObject
) -> list[Difference]:
    """The union side's own top-level keys, one side plain
    (round-4 finding 2): Pydantic puts ``default`` beside ``anyOf``,
    not inside the member, so it compares with the plain side's
    default on its own (the member comparison gets the plain side
    without it, in api_compat._union). Any other key beside the union, outside
    the annotation keys and ``discriminator``, is unclassified when
    it differs from the plain side's: a ``format`` or ``deprecated``
    appearing there was silent, a regression against round 2, but an
    unchanged ``deprecated`` beside a field becoming nullable is not
    a difference at all (task 472 item 1)."""
    union_side = base if any(key in base for key in ("anyOf", "oneOf")) else head
    read_key = "anyOf" if "anyOf" in union_side else "oneOf"
    differences: list[Difference] = []
    if base.get("default") != head.get("default"):
        differences += _r.default_changed(where, direction)
    beside = set(union_side) - {
        read_key,
        "discriminator",
        "default",
        "title",
        "description",
        "examples",
    }
    for key in sorted(beside):
        if _differs(base, head, key):
            differences += _r.both(
                "unclassified", "unclassified", f"{where}: {key} beside union (unrecognised)"
            )
    return differences


def discriminator(where: str, base: JsonObject, head: JsonObject) -> list[Difference]:
    # Only propertyName counts: mapping duplicates the members'
    # consts and names components (round-2 finding 1).
    base_property = _s.obj(base.get("discriminator")).get("propertyName")
    head_property = _s.obj(head.get("discriminator")).get("propertyName")
    # No union guard (round-4 nit, mutation O7): a discriminator on
    # a plain schema is equally unread, so it reports unclassified
    # rather than passing silently.
    if base_property == head_property:
        return []
    return _r.both("unclassified", "unclassified", f"{where}: discriminator changed (unrecognised)")
