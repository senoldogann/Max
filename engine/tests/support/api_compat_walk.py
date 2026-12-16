"""The contract classifier's schema walk (task 365), split from
``support.api_compat`` (task 530), which keeps the routes and the live
socket's messages. ``schema`` compares one resolved schema pair at a
``where`` and recurses through objects, arrays, maps and unions.
"""

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_rules as _r
from support import api_compat_schema as _s
from support import api_compat_sent as _sent
from support import api_compat_siblings as _k
from support.api_compat_rules import Context, Difference, Direction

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


def schema(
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
            differences += schema(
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
        return schema(context, f"{where}{{}}", direction, base_ap, head_ap, seen)
    refused = _r.additional_forbidden(where, direction, base, head)
    if refused is not None:
        return refused
    return _r.both("unclassified", "unclassified", f"{where}: additionalProperties changed")


#: Optional request fields an app sends only when the version answer
#: advertises the named boolean capability, true by default. Task 244: the
#: goal writes send parent_id only under goal_hierarchy. Task 641: a message
#: carries reply_to only under reply_to. Task 761: a schedule create carries
#: its intent id only under schedule_create_id. This is deliberately a closed list,
#: not a generic exception for optional request fields; each client-side
#: guard has its own MaxKit test.
_GATED_REQUEST_FIELDS: dict[str, str] = {
    "POST /v1/goals request.parent_id": "goal_hierarchy",
    "PATCH /v1/goals/{goal_id} request.parent_id": "goal_hierarchy",
    "POST /v1/conversations/{conversation_id}/messages request.reply_to": "reply_to",
    "PUT /v1/conversations/{conversation_id}/messages/{message_id} request.reply_to": "reply_to",
    # Task 691: a message carries source only under message_source.
    "POST /v1/conversations/{conversation_id}/messages request.source": "message_source",
    "PUT /v1/conversations/{conversation_id}/messages/{message_id} request.source": (
        "message_source"
    ),
    # Task 698: the Mac settings save carries instant_commands only
    # when the engine's settings answer reports the switch.
    "PUT /v1/settings request.instant_commands": "message_source",
    "POST /v1/approvals/{approval_id}/decision request.always_allow_site": "always_allow_site",
    "POST /v1/schedules request.id": "schedule_create_id",
}


#: Optional request additions guarded by a newly advertised features-list name.
_FEATURE_REQUEST_FIELDS = {
    "PATCH /v1/conversations/{conversation_id} request.pinned": "conversation_pinning",
    # Task 857: an Automation ask carries bundle_id only under
    # permission_request_all, which also gates the new kind values.
    "POST /v1/permissions/request request.bundle_id": "permission_request_all",
}


def _gated_request_field(context: Context, where: str, required: bool) -> bool:
    """Whether ``where`` is a listed request field its capability advertises."""
    if required:
        return False
    feature = _FEATURE_REQUEST_FIELDS.get(where)
    if feature is not None:
        return feature in context.added_features
    name = _GATED_REQUEST_FIELDS.get(where)
    if name is None:
        return False
    version = _s.obj(context.head_components.get("VersionOut"))
    capability = _s.obj(_s.obj(version.get("properties")).get(name))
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
            if direction == "request" and _gated_request_field(context, field_where, required):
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
            differences += schema(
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
        differences += schema(context, where, direction, base_plain[0], head_plain[0], seen)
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
        differences += schema(
            context, f"{where}<{key}>", direction, base_by_key[key], head_by_key[key], seen
        )
    return differences
