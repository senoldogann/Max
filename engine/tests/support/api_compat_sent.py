"""Response fields the engine always sends (task 530).

``engine/openapi.json`` marks a response field required whenever every
answer carries it, default or not (``maxd.response_model``), and stamps
``info`` with ``SENT_REQUIRED_KEY`` to say so. Two rules follow, both for
the response direction only:

- A response field added as required breaks the new app against the old
  engine, which never sends it, unless HEAD's MaxKit lists it in
  ``optional-response-fields.json``: the new app then decodes it as
  optional (a capability flag on ``GET /v1/version``, task 526). The list
  comes from HEAD, never the baseline tag, because the pair it excuses is
  the new app's: the open-response-fields list is the old app's and comes
  from the tag.
- Re-baselining: while the baseline tag predates the stamp and HEAD carries
  it, a response field present in both that went from optional to
  required is the same wire, not a change, so it is compatible for both
  pairs. Before the stamp, a response field was optional only when it had
  a default or the engine could omit it (``exclude_if``); the schema cannot
  tell the two apart, and it cannot even show a null default, because
  FastAPI writes the document without null values. So the rule assumes no
  field the old engine omitted became always-sent in the same window; the
  design note records that check against the tag
  (docs/architecture/design-gate-defaulted-fields.md). The rule stops
  applying once the newest stable tag carries the stamp.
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
    """A field's required flag changed: the re-baselining case is no change."""
    if context.sent_transition and direction == "response" and now_required:
        return _r.both(
            "compatible",
            "compatible",
            f"{where}: became required (always sent; the baseline predates marking it)",
        )
    return _r.required_changed(where, direction, now_required)
