"""Response fields the engine always sends (task 530).

``engine/openapi.json`` marks a response field required whenever every
answer carries it, default or not (``maxd.response_model``), and stamps
``info`` with ``SENT_REQUIRED_KEY`` to say so. Three rules follow, all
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
- Re-baselining: the stable tags before the stamp published a defaulted
  field as optional though the engine always sent it. The fields that
  differ for that reason alone were measured once against the newest
  unstamped tag and committed (``support.api_compat_rebaseline``); only
  those ``where`` lines are excused, and only while the baseline lacks the
  stamp. Any other field going from optional to required is breaking for
  the new app, as before: the schema cannot tell "defaulted and always
  sent" from "omitted when null", so no general rule could be exact.
  A test fails once a stamped stable tag exists, so the list gets deleted.
"""

from maxd.json_types import JsonObject
from maxd.response_model import SENT_REQUIRED_KEY, SENT_REQUIRED_VALUE
from support import api_compat_rules as _r
from support import api_compat_schema as _s
from support.api_compat_rules import Context, Difference, Direction


def marks_sent(schema: JsonObject) -> bool:
    """Whether the schema marks every always-sent response field required."""
    return _s.obj(schema.get("info")).get(SENT_REQUIRED_KEY) == SENT_REQUIRED_VALUE


def sent_transition(baseline: JsonObject, head: JsonObject) -> bool:
    """The baseline predates the stamp and HEAD carries it."""
    return marks_sent(head) and not marks_sent(baseline)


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
    """A field's required flag changed: a measured re-baselined field, or
    one the new app reads as optional, is no change for either app."""
    if direction == "response" and now_required:
        if where in context.rebaselined:
            return _r.both(
                "compatible",
                "compatible",
                f"{where}: became required (always sent; the baseline predates marking it)",
            )
        if where in context.new_app_optional:
            return _r.both(
                "compatible",
                "compatible",
                f"{where}: became required (the new app reads it as optional)",
            )
    return _r.required_changed(where, direction, now_required)
