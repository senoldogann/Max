"""Classify app/engine contract differences between two OpenAPI schemas (task 365).

The baseline snapshot is the build installed on the owner's
devices, named by the newest ``stable-*`` tag
(``engine/tests/support/openapi_baselines/<tag>.json``); HEAD is
``engine/openapi.json``. After each release install the lead regenerates it
from a checkout of the new tag — from ``engine/`` there, ``uv run python
scripts/generate_openapi.py tests/support/openapi_baselines/stable-YYYYMMDD.json``
— and opens a small PR replacing the previous snapshot and provenance. Every
difference is classified for both supported pairs (old app/new engine and new
app/old engine), because one bump covers both. Comparison is per route and
direction after resolving ``$ref``, never by component name, so a renamed
schema with the same fields is noise. ``title``, ``description`` and
``examples`` are ignored; ``required``, ``enum`` and ``anyOf`` compare as
sets. Anything unrecognised is ``unclassified``: it fails the gate and cannot
be accepted in ``accepted-breaking-changes.md``; extend the classifier with a
rule and a test instead.

What this gate cannot see, so green never reads as "compatible": a changed
meaning with the same type (``timed_out`` gaining chat/tidy/text-job
timeouts), the live socket (``/v1/live`` is not in openapi.json; task 391),
error statuses and codes (401, 403 ``needs_device_proof``/
``needs_device_key``, 426, ``X-Max-API``), and omitted versus null. Only
tagged builds are a supported pair; a second breaking change after a bump and
before the next tag is excused by that bump, correct while only ``stable-*``
builds reach devices.
"""

from dataclasses import dataclass
from typing import Literal

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_schema as _s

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


def _unique(values: list[JsonValue]) -> list[JsonValue]:
    return list({repr(value): value for value in values}.values())


class _Classifier:
    def __init__(
        self, baseline: JsonObject, head: JsonObject, open_response_fields: frozenset[str]
    ) -> None:
        self.baseline_components = _s.schemas(baseline)
        self.head_components = _s.schemas(head)
        self.open_fields = open_response_fields
        self.differences: list[Difference] = []

    def add(self, pair: Pair, verdict: Verdict, detail: str) -> None:
        self.differences.append(Difference(pair, verdict, detail))

    def both(self, old: Verdict, new: Verdict, detail: str) -> None:
        self.add(OLD_APP, old, detail)
        self.add(NEW_APP, new, detail)

    def run(self, baseline: JsonObject, head: JsonObject) -> list[Difference]:
        base_paths = _s.obj(baseline.get("paths"))
        head_paths = _s.obj(head.get("paths"))
        for path in sorted(set(base_paths) | set(head_paths)):
            base_ops = _s.obj(base_paths.get(path))
            head_ops = _s.obj(head_paths.get(path))
            for method in sorted(set(base_ops) | set(head_ops)):
                route = f"{method.upper()} {path}"
                if method not in head_ops:
                    self.both("breaking", "compatible", f"{route}: route removed")
                elif method not in base_ops:
                    self.both("compatible", "breaking", f"{route}: route added")
                else:
                    self._operation(route, _s.obj(base_ops[method]), _s.obj(head_ops[method]))
        return self.differences

    def _operation(self, route: str, base: JsonObject, head: JsonObject) -> None:
        self._parameters(route, base, head)
        base_body = _s.body_schema(base)
        head_body = _s.body_schema(head)
        if base_body is None and head_body is not None:
            self.both("breaking", "compatible", f"{route} request: body added")
        elif base_body is not None and head_body is None:
            self.both("compatible", "breaking", f"{route} request: body removed")
        elif base_body is not None and head_body is not None:
            self._schema(f"{route} request", "request", base_body, head_body, frozenset())
        base_responses = _s.obj(base.get("responses"))
        head_responses = _s.obj(head.get("responses"))
        for status in sorted(set(base_responses) | set(head_responses)):
            where = f"{route} response {status}"
            if status not in head_responses:
                self.both("breaking", "compatible", f"{where}: status removed")
                continue
            if status not in base_responses:
                self.both("compatible", "breaking", f"{where}: status added")
                continue
            base_schema = _s.response_schema(base_responses[status])
            head_schema = _s.response_schema(head_responses[status])
            if base_schema is None and head_schema is None:
                continue
            if base_schema is None or head_schema is None:
                self.both("unclassified", "unclassified", f"{where}: body appeared or vanished")
                continue
            self._schema(where, "response", base_schema, head_schema, frozenset())

    def _parameters(self, route: str, base: JsonObject, head: JsonObject) -> None:
        def by_name(operation: JsonObject) -> dict[str, JsonObject]:
            params = [_s.obj(param) for param in _s.arr(operation.get("parameters"))]
            return {f"{p.get('in')}:{p.get('name')}": p for p in params}

        base_params, head_params = by_name(base), by_name(head)
        for key in sorted(set(base_params) | set(head_params)):
            where = f"{route} parameter {key}"
            if key not in head_params:
                self.both("compatible", "compatible", f"{where}: removed")
                continue
            if key not in base_params:
                required = bool(head_params[key].get("required"))
                self.both(
                    "breaking" if required else "compatible",
                    "compatible",
                    f"{where}: added{' (required)' if required else ''}",
                )
                continue
            base_schema = _s.normalise(
                _s.deep_resolve(
                    base_params[key].get("schema") or {}, self.baseline_components, frozenset()
                )
            )
            head_schema = _s.normalise(
                _s.deep_resolve(
                    head_params[key].get("schema") or {}, self.head_components, frozenset()
                )
            )
            if base_schema == head_schema:
                continue
            base_plain = {k: v for k, v in _s.obj(base_schema).items() if k != "default"}
            head_plain = {k: v for k, v in _s.obj(head_schema).items() if k != "default"}
            if _s.is_array_of(head_plain, base_plain) or _s.is_array_of(base_plain, head_plain):
                # Scalar -> array of it still accepts the old value.
                self.both("compatible", "compatible", f"{where}: scalar became array")
                continue
            self._schema(where, "request", base_schema, head_schema, frozenset())

    def _schema(
        self,
        where: str,
        direction: Direction,
        base: JsonValue,
        head: JsonValue,
        seen: frozenset[str],
    ) -> None:
        base = _s.normalise(_s.deep_resolve(base, self.baseline_components, seen))
        head = _s.normalise(_s.deep_resolve(head, self.head_components, seen))
        if base == head:
            return
        if not isinstance(base, dict) or not isinstance(head, dict):
            self.both("unclassified", "unclassified", f"{where}: schema shape changed")
            return
        if self._union(where, direction, base, head, seen):
            return
        self._enum(where, direction, base, head)
        self._scalar(where, base, head)
        self._object(where, direction, base, head, seen)
        if "items" in base or "items" in head:
            if "items" in base and "items" in head:
                self._schema(f"{where}[]", direction, base["items"], head["items"], seen)
            else:
                self.both("unclassified", "unclassified", f"{where}: array items changed")
        known = {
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
        }
        for key in sorted((set(base) | set(head)) - known):
            if base.get(key) != head.get(key):
                self.both("unclassified", "unclassified", f"{where}: {key} changed (unrecognised)")
        if base.get("format") != head.get("format"):
            self.both("unclassified", "unclassified", f"{where}: format changed")
        if base.get("default") != head.get("default"):
            self.both("compatible", "compatible", f"{where}: default changed")

    def _union(
        self,
        where: str,
        direction: Direction,
        base: JsonObject,
        head: JsonObject,
        seen: frozenset[str],
    ) -> bool:
        base_members = base.get("anyOf") or base.get("oneOf")
        head_members = head.get("anyOf") or head.get("oneOf")
        if base_members is None and head_members is None:
            return False
        base_list: list[JsonValue] = base_members if isinstance(base_members, list) else [base]
        head_list: list[JsonValue] = head_members if isinstance(head_members, list) else [head]
        base_plain = [m for m in base_list if not _s.is_null(m)]
        head_plain = [m for m in head_list if not _s.is_null(m)]
        if (len(base_plain) != len(base_list)) != (len(head_plain) != len(head_list)):
            self._nullable(where, direction, became_nullable=len(head_plain) != len(head_list))
        if len(base_plain) == 1 and len(head_plain) == 1:
            self._schema(where, direction, base_plain[0], head_plain[0], seen)
            return True
        base_keys = {_s.member_key(m, self.baseline_components) for m in base_plain}
        head_keys = {_s.member_key(m, self.head_components) for m in head_plain}
        run_events = _s.is_run_event_union(base, base_plain, self.baseline_components) or (
            _s.is_run_event_union(head, head_plain, self.head_components)
        )
        for key in sorted(head_keys - base_keys):
            if run_events:
                # The baseline app skips a run event whose type it does
                # not know, so a new member cannot break it.
                self.both("compatible", "compatible", f"{where}: run-event member {key} added")
            elif direction == "response":
                self.both("breaking", "compatible", f"{where}: union member {key} added")
            else:
                self.both("compatible", "breaking", f"{where}: union member {key} added")
        for key in sorted(base_keys - head_keys):
            if direction == "response":
                self.both("compatible", "breaking", f"{where}: union member {key} removed")
            else:
                self.both("breaking", "compatible", f"{where}: union member {key} removed")
        # Members present in both compare field by field.
        base_by_key = {_s.member_key(m, self.baseline_components): m for m in base_plain}
        head_by_key = {_s.member_key(m, self.head_components): m for m in head_plain}
        for key in sorted(base_keys & head_keys):
            self._schema(f"{where}<{key}>", direction, base_by_key[key], head_by_key[key], seen)
        return True

    def _nullable(self, where: str, direction: Direction, *, became_nullable: bool) -> None:
        label = "became nullable" if became_nullable else "became non-nullable"
        if direction == "response":
            # Old app decodes a required value; null breaks it. The new
            # app requires the value the old engine may send as null.
            self.both(
                "breaking" if became_nullable else "compatible",
                "compatible" if became_nullable else "breaking",
                f"{where}: {label}",
            )
        else:
            self.both(
                "compatible" if became_nullable else "breaking",
                "breaking" if became_nullable else "compatible",
                f"{where}: {label}",
            )

    def _enum(self, where: str, direction: Direction, base: JsonObject, head: JsonObject) -> None:
        base_values = base.get("enum")
        head_values = head.get("enum")
        if base_values is None and head_values is None:
            return
        if not isinstance(base_values, list) or not isinstance(head_values, list):
            self.both("unclassified", "unclassified", f"{where}: enum appeared or vanished")
            return
        added = [v for v in _unique(head_values) if v not in base_values]
        for value in sorted(added, key=repr):
            if direction == "response":
                open_field = where in self.open_fields
                self.both(
                    "compatible" if open_field else "breaking",
                    "compatible",
                    f"{where}: value {value!r} added"
                    + (" (baseline reads it openly)" if open_field else ""),
                )
            else:
                self.both("compatible", "breaking", f"{where}: value {value!r} added")
        removed = [v for v in _unique(base_values) if v not in head_values]
        for value in sorted(removed, key=repr):
            if direction == "response":
                self.both("compatible", "breaking", f"{where}: value {value!r} removed")
            else:
                self.both("breaking", "compatible", f"{where}: value {value!r} removed")

    def _scalar(self, where: str, base: JsonObject, head: JsonObject) -> None:
        if base.get("type") != head.get("type") and "enum" not in base and "enum" not in head:
            self.both(
                "breaking",
                "breaking",
                f"{where}: type {base.get('type')!r} -> {head.get('type')!r}",
            )

    def _object(
        self,
        where: str,
        direction: Direction,
        base: JsonObject,
        head: JsonObject,
        seen: frozenset[str],
    ) -> None:
        base_props = _s.obj(base.get("properties"))
        head_props = _s.obj(head.get("properties"))
        if not base_props and not head_props:
            return
        base_required = {v for v in _s.arr(base.get("required")) if isinstance(v, str)}
        head_required = {v for v in _s.arr(head.get("required")) if isinstance(v, str)}
        for field in sorted(set(base_props) | set(head_props)):
            field_where = f"{where}.{field}"
            if field not in head_props:
                self._field_removed(field_where, direction, head, field in base_required)
            elif field not in base_props:
                self._field_added(field_where, direction, base, field in head_required)
            else:
                if (field in base_required) != (field in head_required):
                    self._required_changed(field_where, direction, field in head_required)
                self._schema(field_where, direction, base_props[field], head_props[field], seen)

    def _field_added(
        self, where: str, direction: Direction, base: JsonObject, required: bool
    ) -> None:
        suffix = " (required)" if required else ""
        if direction == "response":
            # Old app ignores the new key; the new app may require a
            # value the old engine never sends.
            self.both(
                "compatible",
                "breaking" if required else "compatible",
                f"{where}: field added{suffix}",
            )
        else:
            # Old app never sends it (breaking only if now required);
            # the new app sends it to an old engine that may forbid
            # unknown fields (the schedule proof case).
            forbids = base.get("additionalProperties") is False
            self.both(
                "breaking" if required else "compatible",
                "breaking" if forbids else "compatible",
                f"{where}: field added{suffix}",
            )

    def _field_removed(
        self, where: str, direction: Direction, head: JsonObject, was_required: bool
    ) -> None:
        if direction == "response":
            self.both("breaking", "compatible", f"{where}: field removed")
        else:
            forbids = head.get("additionalProperties") is False
            self.both(
                "breaking" if forbids else "compatible",
                "breaking" if was_required else "compatible",
                f"{where}: field removed",
            )

    def _required_changed(self, where: str, direction: Direction, now_required: bool) -> None:
        label = "became required" if now_required else "became optional"
        if direction == "response":
            self.both(
                "compatible" if now_required else "breaking",
                "breaking" if now_required else "compatible",
                f"{where}: {label}",
            )
        else:
            self.both(
                "breaking" if now_required else "compatible",
                "compatible" if now_required else "breaking",
                f"{where}: {label}",
            )


def classify(
    baseline: JsonObject,
    head: JsonObject,
    open_response_fields: frozenset[str] = frozenset(),
) -> list[Difference]:
    """Every difference between the schemas, classified for both pairs.

    ``open_response_fields`` names response fields (``"GET /v1/activity
    response 200[].state"``) the baseline app reads openly, proven by
    the baseline build's own test; a new value there is compatible
    for the old app. The list comes from the baseline tag, never HEAD.
    """
    return _Classifier(baseline, head, open_response_fields).run(baseline, head)


def api_version_of(schema: JsonObject) -> int | None:
    """The schema's ``info.x-max-api-version``, or None before it existed."""
    value = _s.obj(schema.get("info")).get("x-max-api-version")
    return value if isinstance(value, int) and not isinstance(value, bool) else None
