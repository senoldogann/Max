"""Response fields the engine always sends (task 530).

``engine/openapi.json`` marks a response field required whenever every
answer carries it, default or not (``maxd.response_model``), and stamps
``info`` with ``SENT_REQUIRED_KEY`` to say so. Two rules follow, both
for the response direction only:

- A response field added as required breaks the new app against the old
  engine, which never sends it, unless HEAD's MaxKit lists it in
  ``optional-response-fields.json``: the new app then decodes it as
  optional (a capability flag on ``GET /v1/version``, task 526). The list
  comes from HEAD, never the baseline tag, because the pair it excuses is
  the new app's: the open-response-fields list is the old app's and comes
  from the tag. MaxKit's ``OptionalResponseFieldsTests`` proves each entry.
- A response field that becomes required is excused by the same list, for
  the same reason: the new app still reads it as optional.
- Any other response field going from optional to required is breaking
  for the new app: the schema cannot tell "defaulted and always sent" from
  "omitted when null". The one-time re-baselining list for the unstamped
  tags was deleted once stable-20261215 carried the stamp (task 530).
"""

from maxd.json_types import JsonObject
from support import api_compat_rules as _r
from support.api_compat_rules import Context, Difference, Direction


def field_added(
    context: Context, where: str, direction: Direction, base: JsonObject, required: bool
) -> list[Difference]:
    """A field added: the new app's optional reading excuses a required one."""
    if direction == "response" and required and where in context.new_app_optional:
        return _r.both(
            "compatible",
            "compatible",
            f"{where}: field added (required; the new app reads it as optional)",
        )
    return _r.field_added(where, direction, base, required)


def required_changed(
    context: Context,
    where: str,
    direction: Direction,
    now_required: bool,
) -> list[Difference]:
    """A field's required flag changed: one the new app reads as optional
    is no change for either app."""
    if direction == "response" and now_required and where in context.new_app_optional:
        return _r.both(
            "compatible",
            "compatible",
            f"{where}: became required (the new app reads it as optional)",
        )
    return _r.required_changed(where, direction, now_required)
