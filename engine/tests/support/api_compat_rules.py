"""The contract classifier's leaf rules: pure functions returning differences.

Split from api_compat.py (task 365 review item 12), which keeps the
walk. Every rule returns the differences it found for both pairs;
callers concatenate, nothing appends to shared state.
"""

from dataclasses import dataclass
from typing import Literal

from maxd.json_types import JsonObject, JsonValue

Pair = Literal["old_app_new_engine", "new_app_old_engine"]
Verdict = Literal["breaking", "compatible", "unclassified"]
Direction = Literal["request", "response"]

OLD_APP: Pair = "old_app_new_engine"
NEW_APP: Pair = "new_app_old_engine"


@dataclass(frozen=True)
class Difference:
    """One classified difference, for one pair."""

    pair: Pair
    verdict: Verdict
    detail: str

    def line(self) -> str:
        return f"{self.verdict} ({self.pair}): {self.detail}"


@dataclass(frozen=True)
class Context:
    """What the walk carries: both component maps, the open and optional fields."""

    baseline_components: JsonObject
    head_components: JsonObject
    open_fields: frozenset[str]
    #: Response fields the new app reads as optional, from HEAD (task 530).
    new_app_optional: frozenset[str] = frozenset()


def both(old: Verdict, new: Verdict, detail: str) -> list[Difference]:
    """One difference per pair: old app/new engine, then new app/old engine."""
    return [Difference(OLD_APP, old, detail), Difference(NEW_APP, new, detail)]


def _unique(values: list[JsonValue]) -> list[JsonValue]:
    return list({repr(value): value for value in values}.values())


def nullable(where: str, direction: Direction, *, became_nullable: bool) -> list[Difference]:
    label = "became nullable" if became_nullable else "became non-nullable"
    if direction == "response":
        # Old app decodes a required value; null breaks it. The new
        # app requires the value the old engine may send as null.
        return both(
            "breaking" if became_nullable else "compatible",
            "compatible" if became_nullable else "breaking",
            f"{where}: {label}",
        )
    return both(
        "compatible" if became_nullable else "breaking",
        "breaking" if became_nullable else "compatible",
        f"{where}: {label}",
    )


def enum(
    context: Context, where: str, direction: Direction, base: JsonObject, head: JsonObject
) -> list[Difference]:
    base_values = base.get("enum")
    head_values = head.get("enum")
    if base_values is None and head_values is None:
        return []
    if not isinstance(base_values, list) or not isinstance(head_values, list):
        return both("unclassified", "unclassified", f"{where}: enum appeared or vanished")
    differences: list[Difference] = []
    added = [v for v in _unique(head_values) if v not in base_values]
    for value in sorted(added, key=repr):
        if direction == "response":
            open_field = where in context.open_fields
            differences += both(
                "compatible" if open_field else "breaking",
                "compatible",
                f"{where}: value {value!r} added"
                + (" (baseline reads it openly)" if open_field else ""),
            )
        else:
            # A request value added breaks neither pair: an older app
            # only sends values that already existed, and a newer app
            # sends the new value only where the engine serves it, the
            # same gating the route-added rule relies on.
            differences += both("compatible", "compatible", f"{where}: value {value!r} added")
    removed = [v for v in _unique(base_values) if v not in head_values]
    for value in sorted(removed, key=repr):
        if direction == "response":
            differences += both("compatible", "breaking", f"{where}: value {value!r} removed")
        else:
            differences += both("breaking", "compatible", f"{where}: value {value!r} removed")
    return differences


def scalar(where: str, base: JsonObject, head: JsonObject) -> list[Difference]:
    if base.get("type") != head.get("type") and "enum" not in base and "enum" not in head:
        return both(
            "breaking",
            "breaking",
            f"{where}: type {base.get('type')!r} -> {head.get('type')!r}",
        )
    return []


#: Request fields the new app sends only behind a ``GET /v1/version``
#: feature, so an old engine that forbids unknown fields never receives
#: one. Today only the decision's ``always_allow_site``, guarded by the
#: feature of the same name and encoded only when true (task 246, t3
#: decision 5679). The widened-bound twin is ``GUARDED_REQUEST_BOUNDS``
#: below; added routes have their own list, ``guarded-routes.json`` in
#: MaxKit (support.api_compat_guarded).
GUARDED_REQUEST_FIELDS = frozenset(
    {"POST /v1/approvals/{approval_id}/decision request.always_allow_site"}
)


def field_added(
    where: str, direction: Direction, base: JsonObject, required: bool
) -> list[Difference]:
    suffix = " (required)" if required else ""
    if direction == "response":
        # Old app ignores the new key; the new app may require a
        # value the old engine never sends.
        return both(
            "compatible",
            "breaking" if required else "compatible",
            f"{where}: field added{suffix}",
        )
    # Old app never sends it (breaking only if now required); the new
    # app sends it to an old engine that may forbid unknown fields
    # (the schedule proof case). A guarded field is the exception: the
    # new app sends it only after the version answer listed the
    # feature, so the old engine never sees it. A required field
    # cannot be left out, so the guard cannot excuse one.
    forbids = base.get("additionalProperties") is False
    guarded = where in GUARDED_REQUEST_FIELDS and not required
    return both(
        "breaking" if required else "compatible",
        "breaking" if forbids and not guarded else "compatible",
        f"{where}: field added{suffix}" + (" (capability-guarded)" if guarded else ""),
    )


def field_removed(where: str, direction: Direction, was_required: bool) -> list[Difference]:
    if direction == "response":
        return both("breaking", "compatible", f"{where}: field removed")
    # The old app still sends it and its meaning (an idempotency key,
    # say) is silently lost, whatever additionalProperties allows
    # (review item 6); the new app stops sending a field the old
    # engine may have required.
    return both(
        "breaking",
        "breaking" if was_required else "compatible",
        f"{where}: field removed",
    )


def required_changed(where: str, direction: Direction, now_required: bool) -> list[Difference]:
    label = "became required" if now_required else "became optional"
    if direction == "response":
        return both(
            "compatible" if now_required else "breaking",
            "breaking" if now_required else "compatible",
            f"{where}: {label}",
        )
    return both(
        "breaking" if now_required else "compatible",
        "compatible" if now_required else "breaking",
        f"{where}: {label}",
    )


def default_changed(where: str, direction: Direction) -> list[Difference]:
    # A request default the old app relies on by omitting the
    # field: changing it changes what it gets (review item 9).
    return both(
        "breaking" if direction == "request" else "compatible",
        "compatible",
        f"{where}: default changed",
    )


#: Schema keys that bound a string's length or an array's count.
_BOUND_KEYS: tuple[str, ...] = ("minLength", "maxLength", "minItems", "maxItems")

#: Bounds where a smaller value is the wider one.
_LOWER_BOUNDS = frozenset({"minLength", "minItems"})

#: Request fields whose wider bound the new app sends only behind a
#: ``GET /v1/version`` feature, so an old engine never receives it. Today only
#: the empty ``text`` beside ``attachment_ids``, guarded by ``attachments``
#: (docs/composer-attachments.md). Added routes have their own list,
#: ``guarded-routes.json`` in MaxKit (support.api_compat_guarded).
GUARDED_REQUEST_BOUNDS = frozenset(
    {"POST /v1/conversations/{conversation_id}/messages request.text"}
)

#: The exact guarded bound moves: field, key, old minimum, new minimum. Only the
#: empty-text widening (1 -> 0) rides the ``attachments`` feature; any other
#: bound changing on the same field is still not guarded.
_GUARDED_BOUND_MOVES: dict[str, frozenset[tuple[str, int, int]]] = {
    "POST /v1/conversations/{conversation_id}/messages request.text": frozenset(
        {("minLength", 1, 0)}
    )
}


def bounds(
    where: str, direction: Direction, base: JsonObject, head: JsonObject
) -> list[Difference]:
    """A request's length or count bound moving.

    A wider request bound accepts everything the older app sends, so it is
    compatible for that pair. For the newer app it is breaking: an older
    engine answers the wider value with 422. The one exception is the exact
    guarded widening in :data:`_GUARDED_BOUND_MOVES`, which the newer app
    sends only after the version answer listed the feature that widened it.
    A narrower bound refuses values the older app already sends, and is
    breaking for it. A response bound stays unclassified: this rule reasons
    about what a client
    may send, and nothing has needed the other direction yet.
    """
    differences: list[Difference] = []
    for key in _BOUND_KEYS:
        base_value, head_value = base.get(key), head.get(key)
        if base_value == head_value:
            continue
        if (
            direction != "request"
            or not isinstance(base_value, int)
            or not isinstance(head_value, int)
        ):
            differences += both("unclassified", "unclassified", f"{where}: {key} changed")
            continue
        wider = head_value <= base_value if key in _LOWER_BOUNDS else head_value >= base_value
        if not wider:
            differences += both("breaking", "compatible", f"{where}: {key} narrowed")
        elif (key, base_value, head_value) in _GUARDED_BOUND_MOVES.get(where, frozenset()):
            differences += both(
                "compatible", "compatible", f"{where}: {key} widened (capability-guarded)"
            )
        else:
            differences += both("compatible", "breaking", f"{where}: {key} widened")
    return differences


def additional_forbidden(
    where: str, direction: Direction, base: JsonObject, head: JsonObject
) -> list[Difference] | None:
    """A fixed request record that starts refusing unknown fields.

    ``extra="forbid"`` on a request body is how a new engine answers an
    unknown field it would otherwise ignore (``attachment_ids`` on an engine
    without composer attachments). The older app sends only fields it knows,
    so nothing it does becomes an error; the newer app's extra field is either
    understood or refused, never silently dropped. ``None`` sends the caller
    back to its unclassified answer, which is where a free-form map belongs: a
    dict field's arbitrary keys are a client's data, and refusing them breaks
    what the older app sends.

    The old-app verdict rests on one assumption: no shipped app sends a field
    the engine ignores. While that holds, refusing unknown fields refuses
    nothing an older app sends. A shipped app that starts sending an extra
    field (a typo, a field an older engine dropped) makes this rule wrong for
    that body, and the rule must then compare the fields that app sends.
    """
    if direction != "request":
        return None
    if (
        base.get("additionalProperties") is not None
        or head.get("additionalProperties") is not False
    ):
        return None
    if "properties" not in base:
        return None
    return both("compatible", "compatible", f"{where}: unknown fields refused")
