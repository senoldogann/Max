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
    """What the walk carries: both component maps and the open fields."""

    baseline_components: JsonObject
    head_components: JsonObject
    open_fields: frozenset[str]


def both(old: Verdict, new: Verdict, detail: str) -> list[Difference]:
    """One difference per pair: old app/new engine, then new app/old engine."""
    return [Difference(OLD_APP, old, detail), Difference(NEW_APP, new, detail)]


def added_route(route: str, operation: JsonObject) -> list[Difference]:
    """Only exempt the optional read with a tested MaxKit missing-route fallback."""
    if route == "GET /v1/runs/{run_id}/steps" and operation.get("x-max-optional") is True:
        return both("compatible", "compatible", f"{route}: optional read added")
    return both("compatible", "breaking", f"{route}: route added")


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
            differences += both("compatible", "breaking", f"{where}: value {value!r} added")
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
    # (the schedule proof case).
    forbids = base.get("additionalProperties") is False
    return both(
        "breaking" if required else "compatible",
        "breaking" if forbids else "compatible",
        f"{where}: field added{suffix}",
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
