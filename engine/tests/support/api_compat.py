"""Classify app/engine contract differences between two OpenAPI schemas (task 365).

The baseline is the build installed on the owner's devices: the
newest ``stable-*`` tag's own committed ``engine/openapi.json``,
read with ``git show`` by the gate test; HEAD is this checkout's
``engine/openapi.json``. Every difference is classified for both
supported pairs (old app/new engine and new app/old engine), because
one bump covers both. Comparison is per route and direction after
resolving ``$ref``, never by component name, so a renamed schema
with the same fields is noise. ``title``, ``description`` and
``examples`` are ignored as schema annotations (never as field
names); ``required``, ``enum`` and ``anyOf`` compare as sets.
Anything unrecognised is ``unclassified``: it fails the gate and
cannot be accepted in ``accepted-breaking-changes.md``; extend the
classifier with a rule and a test instead.

What this gate cannot see, so green never reads as "compatible"
(the one place this list lives; docs and failure messages point
here): a changed meaning with the same type (``timed_out`` gaining
chat/tidy/text-job timeouts), the live socket's binary frames and
close codes (its JSON messages are ``engine/live-schema.json``,
compared by ``classify_live`` once a stable tag carries that file;
task 391), error statuses and codes (401, 403
``needs_device_proof``/``needs_device_key``, 426, ``X-Max-API``),
and omitted versus null. A route added is compatible for both pairs
by the project's rule that an app reaches a new route only when
``GET /v1/version`` lists its feature; the gate cannot read the app's
gating. A value added to a request enum (a parameter or a request
body field) is likewise compatible for both pairs: an older app
only sends values that already existed, and a newer app sends the
new value only where the engine serves it; removing a request
value still breaks the old app, and response values keep their
open-fields rule.

An untagged union becoming a discriminated one is visible but
over-strict: it reports unclassified until a rule exists. Only
tagged builds are a
supported pair; a second breaking change after a bump and before
the next tag is excused by that bump, correct while only
``stable-*`` builds reach devices.
"""

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_rules as _r
from support import api_compat_schema as _s
from support import api_compat_sent as _sent
from support import api_compat_siblings as _k
from support.api_compat_rules import NEW_APP, OLD_APP, Context, Difference, Direction

__all__ = ["NEW_APP", "OLD_APP", "Difference", "api_version_of", "classify", "classify_live"]

#: The unions whose new members the baseline app skips by design, in the
#: response direction only (review item 2): run events, and the typed items
#: of a stored message (the app draws the types it knows and the reply's own
#: ``text`` carries the rest, docs/rich-replies.md).
_SKIPPED_MEMBER_WHERES = frozenset(
    {
        "GET /v1/runs/{run_id}/events response 200",
        "GET /v1/conversations/{conversation_id}/messages response 200[].items[]",
    }
)


def classify(
    baseline: JsonObject,
    head: JsonObject,
    open_response_fields: frozenset[str],
    new_app_optional: frozenset[str] = frozenset(),
) -> list[Difference]:
    """Every difference between the schemas, classified for both pairs.

    ``open_response_fields`` names response fields the baseline app
    reads openly, proven by the baseline build's own test; the list
    comes from the baseline tag, never HEAD (review item 12).
    ``new_app_optional`` names response fields HEAD's app decodes as
    optional, from HEAD (support.api_compat_sent, task 530).
    """
    context = Context(
        _s.schemas(baseline),
        _s.schemas(head),
        open_response_fields,
        new_app_optional,
        _sent.sent_transition(baseline, head),
    )
    differences: list[Difference] = []
    base_paths = _s.obj(baseline.get("paths"))
    head_paths = _s.obj(head.get("paths"))
    for path in sorted(set(base_paths) | set(head_paths)):
        base_ops = _s.obj(base_paths.get(path))
        head_ops = _s.obj(head_paths.get(path))
        for method in sorted(set(base_ops) | set(head_ops)):
            route = f"{method.upper()} {path}"
            if method not in head_ops:
                differences += _r.both("breaking", "compatible", f"{route}: route removed")
            elif method not in base_ops:
                # An app reaches a new route only when `GET /v1/version`
                # lists its feature in `features`, so an engine without the
                # route never sees the call and both pairs still work. The
                # classifier cannot read that gating, so this rule is the
                # project's: a route added to the schema is compatible, and
                # every such route is behind a listed feature (see
                # docs/architecture/engine-api.md, Versions).
                differences += _r.both("compatible", "compatible", f"{route}: route added")
            else:
                differences += _operation(
                    context, route, _s.obj(base_ops[method]), _s.obj(head_ops[method])
                )
    return differences


#: The live schema's sections, with the direction each message travels:
#: a client message is a request the old engine may refuse, a server
#: message a response the old app may not decode.
_LIVE_SECTIONS: tuple[tuple[str, str, Direction], ...] = (
    ("client_messages", "client", "request"),
    ("server_messages", "server", "response"),
)

_LIVE_KEYS = {"info", "components", *(section for section, _side, _direction in _LIVE_SECTIONS)}


def classify_live(
    baseline: JsonObject, head: JsonObject, open_response_fields: frozenset[str]
) -> list[Difference]:
    """Every difference between two live-socket schemas (task 391).

    ``engine/live-schema.json`` names each JSON message of
    ``/v1/live``; a message present in both compares field by field
    through the same walk and rules as an OpenAPI operation, client
    messages in the request direction and server messages in the
    response direction. A message only in HEAD or only in the
    baseline classifies like a union member added or removed in
    that direction: a new client message breaks the new app against
    the old engine, which answers it with an error; a new server
    message breaks the old app, which cannot decode it. An
    open-response-fields entry names a server field the baseline
    app reads openly by its ``where`` here, for example
    ``GET /v1/live server LiveHandOverReplyMessage.control``.
    """
    context = Context(_s.schemas(baseline), _s.schemas(head), open_response_fields)
    differences: list[Difference] = []
    for key in sorted((set(baseline) | set(head)) - _LIVE_KEYS):
        differences += _r.both(
            "unclassified", "unclassified", f"GET /v1/live: {key} changed (unrecognised)"
        )
    for section, side, direction in _LIVE_SECTIONS:
        base_messages = _s.obj(baseline.get(section))
        head_messages = _s.obj(head.get(section))
        for name in sorted(set(base_messages) | set(head_messages)):
            where = f"GET /v1/live {side} {name}"
            if name not in head_messages:
                differences += _r.both(
                    "breaking" if direction == "request" else "compatible",
                    "compatible" if direction == "request" else "breaking",
                    f"{where}: message removed",
                )
            elif name not in base_messages:
                differences += _r.both(
                    "compatible" if direction == "request" else "breaking",
                    "breaking" if direction == "request" else "compatible",
                    f"{where}: message added",
                )
            else:
                differences += _schema(
                    context,
                    where,
                    direction,
                    base_messages[name],
                    head_messages[name],
                    frozenset(),
                )
    return differences


def api_version_of(schema: JsonObject) -> int | None:
    """The schema's ``info.x-max-api-version``, or None before it existed."""
    value = _s.obj(schema.get("info")).get("x-max-api-version")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _media(where: str, base: set[str], head: set[str]) -> list[Difference]:
    """Media types as key sets (item 5): a change where both sides
    declare a body is unclassified until a rule exists."""
    if not base or not head or base == head:
        return []
    return _r.both(
        "unclassified", "unclassified", f"{where}: media types {sorted(base)} -> {sorted(head)}"
    )


def _operation(
    context: Context, route: str, base: JsonObject, head: JsonObject
) -> list[Difference]:
    differences = _parameters(context, route, base, head)
    differences += _media(f"{route} request", _s.request_media(base), _s.request_media(head))
    base_body = _s.body_schema(base)
    head_body = _s.body_schema(head)
    if base_body is None and head_body is not None:
        differences += _r.both("breaking", "compatible", f"{route} request: body added")
    elif base_body is not None and head_body is None:
        differences += _r.both("compatible", "breaking", f"{route} request: body removed")
    elif base_body is not None and head_body is not None:
        differences += _schema(
            context, f"{route} request", "request", base_body, head_body, frozenset()
        )
    base_responses = _s.obj(base.get("responses"))
    head_responses = _s.obj(head.get("responses"))
    for status in sorted(set(base_responses) | set(head_responses)):
        where = f"{route} response {status}"
        if status not in head_responses:
            differences += _r.both("breaking", "compatible", f"{where}: status removed")
            continue
        if status not in base_responses:
            differences += _r.both("compatible", "breaking", f"{where}: status added")
            continue
        differences += _media(
            where,
            _s.response_media(base_responses[status]),
            _s.response_media(head_responses[status]),
        )
        base_schema = _s.response_schema(base_responses[status])
        head_schema = _s.response_schema(head_responses[status])
        if base_schema is None and head_schema is None:
            continue
        if base_schema is None or head_schema is None:
            differences += _r.both(
                "unclassified", "unclassified", f"{where}: body appeared or vanished"
            )
            continue
        differences += _schema(context, where, "response", base_schema, head_schema, frozenset())
    return differences


def _parameters(
    context: Context, route: str, base: JsonObject, head: JsonObject
) -> list[Difference]:
    def by_name(operation: JsonObject) -> dict[str, JsonObject]:
        params = [_s.obj(param) for param in _s.arr(operation.get("parameters"))]
        return {f"{p.get('in')}:{p.get('name')}": p for p in params}

    differences: list[Difference] = []
    base_params, head_params = by_name(base), by_name(head)
    for key in sorted(set(base_params) | set(head_params)):
        where = f"{route} parameter {key}"
        if key not in head_params:
            # The old app still sends it; its meaning is lost (item 3).
            differences += _r.both("breaking", "compatible", f"{where}: removed")
            continue
        if key not in base_params:
            required = bool(head_params[key].get("required"))
            differences += _r.both(
                "breaking" if required else "compatible",
                "compatible",
                f"{where}: added{' (required)' if required else ''}",
            )
            continue
        if bool(base_params[key].get("required")) != bool(head_params[key].get("required")):
            differences += _r.required_changed(
                where, "request", bool(head_params[key].get("required"))
            )
        base_schema = _s.normalise(
            _s.deep_resolve(
                base_params[key].get("schema") or {}, context.baseline_components, frozenset()
            )
        )
        head_schema = _s.normalise(
            _s.deep_resolve(
                head_params[key].get("schema") or {}, context.head_components, frozenset()
            )
        )
        if base_schema == head_schema:
            continue
        base_plain = {k: v for k, v in _s.obj(base_schema).items() if k != "default"}
        head_plain = {k: v for k, v in _s.obj(head_schema).items() if k != "default"}
        if _s.is_array_of(head_plain, base_plain):
            # Scalar -> array of it still accepts the old value; the
            # reverse does not (review item 3).
            differences += _r.both("compatible", "compatible", f"{where}: scalar became array")
            continue
        differences += _schema(context, where, "request", base_schema, head_schema, frozenset())
    return differences


def _schema(
    context: Context,
    where: str,
    direction: Direction,
    base: JsonValue,
    head: JsonValue,
    seen: frozenset[str],
) -> list[Difference]:
    base = _s.normalise(_s.deep_resolve(base, context.baseline_components, seen))
    head = _s.normalise(_s.deep_resolve(head, context.head_components, seen))
    if base == head:
        return []
    if not isinstance(base, dict) or not isinstance(head, dict):
        return _r.both("unclassified", "unclassified", f"{where}: schema shape changed")
    union = _union(context, where, direction, base, head, seen)
    if union is not None:
        if any(key in base for key in ("anyOf", "oneOf")) and any(
            key in head for key in ("anyOf", "oneOf")
        ):
            # Keys beside anyOf/oneOf are still compared (item 8).
            return (
                union
                + _k.siblings(where, direction, base, head)
                + _k.beside_union(where, base, head)
            )
        # One side plain: its keys are the single member, already
        # compared by the union rule; comparing the top level again
        # made a nullable title unclassified (round-3 finding 1).
        # The union side's own top-level keys are not the member's,
        # so they are read on their own (round-4 finding 2).
        return (
            union
            + _k.discriminator(where, base, head)
            + _k.one_sided_top(where, direction, base, head)
        )
    differences = _r.enum(context, where, direction, base, head)
    differences += _r.scalar(where, base, head)
    differences += _r.bounds(where, direction, base, head)
    differences += _object(context, where, direction, base, head, seen)
    differences += _additional(context, where, direction, base, head, seen)
    if "items" in base or "items" in head:
        if "items" in base and "items" in head:
            differences += _schema(
                context, f"{where}[]", direction, base["items"], head["items"], seen
            )
        else:
            differences += _r.both("unclassified", "unclassified", f"{where}: array items changed")
    differences += _k.siblings(where, direction, base, head)
    return differences


def _additional(
    context: Context,
    where: str,
    direction: Direction,
    base: JsonObject,
    head: JsonObject,
    seen: frozenset[str],
) -> list[Difference]:
    """A dict field's value schema is compared (review item 4)."""
    base_ap = base.get("additionalProperties")
    head_ap = head.get("additionalProperties")
    if base_ap == head_ap:
        return []
    if isinstance(base_ap, dict) and isinstance(head_ap, dict):
        return _schema(context, f"{where}{{}}", direction, base_ap, head_ap, seen)
    refused = _r.additional_forbidden(where, direction, base, head)
    if refused is not None:
        return refused
    return _r.both("unclassified", "unclassified", f"{where}: additionalProperties changed")


def _gated_goal_parent(context: Context, where: str, required: bool) -> bool:
    """Task 244: these two writes only send parent_id when version advertises it.

    This is deliberately not a generic exception for optional request fields.
    The client-side guard has a separate MaxKit test.
    """
    if required or where not in {
        "POST /v1/goals request.parent_id",
        "PATCH /v1/goals/{goal_id} request.parent_id",
    }:
        return False
    version = _s.obj(context.head_components.get("VersionOut"))
    capability = _s.obj(_s.obj(version.get("properties")).get("goal_hierarchy"))
    return capability.get("type") == "boolean" and capability.get("default") is True


def _object(
    context: Context,
    where: str,
    direction: Direction,
    base: JsonObject,
    head: JsonObject,
    seen: frozenset[str],
) -> list[Difference]:
    base_props = _s.obj(base.get("properties"))
    head_props = _s.obj(head.get("properties"))
    if not base_props and not head_props:
        return []
    base_required = {v for v in _s.arr(base.get("required")) if isinstance(v, str)}
    head_required = {v for v in _s.arr(head.get("required")) if isinstance(v, str)}
    differences: list[Difference] = []
    for field in sorted(set(base_props) | set(head_props)):
        field_where = f"{where}.{field}"
        if field not in head_props:
            differences += _r.field_removed(field_where, direction, field in base_required)
        elif field not in base_props:
            required = field in head_required
            if direction == "request" and _gated_goal_parent(context, field_where, required):
                differences += _r.both(
                    "compatible", "compatible", f"{field_where}: capability-gated field added"
                )
            else:
                differences += _sent.field_added(context, field_where, direction, base, required)
        else:
            if (field in base_required) != (field in head_required):
                differences += _sent.required_changed(
                    context, field_where, direction, field in head_required
                )
            differences += _schema(
                context, field_where, direction, base_props[field], head_props[field], seen
            )
    return differences


#: Keys that describe the member itself, never a top-level key beside
#: a union: a plain side keeps them in the member comparison.
_MEMBER_SHAPE_KEYS = {
    "type",
    "enum",
    "const",
    "properties",
    "required",
    "items",
    "additionalProperties",
    "anyOf",
    "oneOf",
}


def _plain_side(side: JsonObject, other: JsonObject) -> JsonObject:
    """A plain side as the union's single member.

    It enters without its ``default``, which compares at the top
    level (round-4 finding 2), and without any other non-shape key
    the union side carries beside its union (``deprecated``,
    ``format``): those compare at the top level too, in
    ``one_sided_top``, so an unchanged one is not also reported
    against the member, which does not carry it (task 472 item 1).
    """
    beside: set[str] = set(other) if any(key in other for key in ("anyOf", "oneOf")) else set()
    return {
        key: value
        for key, value in side.items()
        if key != "default" and (key in _MEMBER_SHAPE_KEYS or key not in beside)
    }


def _union(
    context: Context,
    where: str,
    direction: Direction,
    base: JsonObject,
    head: JsonObject,
    seen: frozenset[str],
) -> list[Difference] | None:
    base_members = base.get("anyOf") or base.get("oneOf")
    head_members = head.get("anyOf") or head.get("oneOf")
    if base_members is None and head_members is None:
        return None
    base_plain_side = _plain_side(base, head)
    head_plain_side = _plain_side(head, base)
    base_list: list[JsonValue] = (
        base_members if isinstance(base_members, list) else [base_plain_side]
    )
    head_list: list[JsonValue] = (
        head_members if isinstance(head_members, list) else [head_plain_side]
    )
    base_plain = [m for m in base_list if not _s.is_null(m)]
    head_plain = [m for m in head_list if not _s.is_null(m)]
    differences: list[Difference] = []
    if (len(base_plain) != len(base_list)) != (len(head_plain) != len(head_list)):
        differences += _r.nullable(
            where, direction, became_nullable=len(head_plain) != len(head_list)
        )
    if len(base_plain) == 1 and len(head_plain) == 1:
        differences += _schema(context, where, direction, base_plain[0], head_plain[0], seen)
        return differences
    base_keys = {_s.member_key(m, context.baseline_components) for m in base_plain}
    head_keys = {_s.member_key(m, context.head_components) for m in head_plain}
    skipped = where in _SKIPPED_MEMBER_WHERES and direction == "response"
    for key in sorted(head_keys - base_keys):
        if skipped:
            # The baseline app skips a run event or a message item whose
            # type it does not know, so a new member cannot break it.
            differences += _r.both(
                "compatible", "compatible", f"{where}: skipped-type member {key} added"
            )
        elif direction == "response":
            differences += _r.both("breaking", "compatible", f"{where}: union member {key} added")
        else:
            differences += _r.both("compatible", "breaking", f"{where}: union member {key} added")
    for key in sorted(base_keys - head_keys):
        if direction == "response":
            differences += _r.both("compatible", "breaking", f"{where}: union member {key} removed")
        else:
            differences += _r.both("breaking", "compatible", f"{where}: union member {key} removed")
    # Members present in both compare field by field.
    base_by_key = {_s.member_key(m, context.baseline_components): m for m in base_plain}
    head_by_key = {_s.member_key(m, context.head_components): m for m in head_plain}
    for key in sorted(base_keys & head_keys):
        differences += _schema(
            context, f"{where}<{key}>", direction, base_by_key[key], head_by_key[key], seen
        )
    return differences
