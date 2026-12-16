# Design: the contract gate sees a response field added with a default (task 530)

Status: landed. Reviewed once (accept with changes); every change was taken, see
"After the review" at the end. The contract is in `engine-api/versions.md` (Versions).

## Problem

`engine/openapi.json` marks a response field required only when its pydantic field has no default.
`ScheduleOut.required` is `[prompt, kind, id, last_slot, created_at]`, though every answer carries
`timezone`, `needs_desktop`, `approval_mode`, `provider`, `enabled` and `consecutive_failures`, and the
Swift `Schedule` requires the first five. The gate's rule for the new app with the old engine
(`api_compat_rules.field_added`) calls an added response field breaking only when it is required. So a
new response field declared with a default reads as "field added", compatible, while a new app that
requires it fails to decode the stable engine's answer, and the gate stays green. This holds for every
response model with a defaulted field.

Task 526 relies on the same rule the other way round: capability flags on `GET /v1/version` are declared
with a default so they are not required, and the app reads them as optional.

## What the code says

1. FastAPI already builds response schemas in serialization mode (`separate_input_output_schemas`
   defaults to on). The gap is pydantic's rule, which treats a defaulted field as optional in both
   modes unless the model sets `json_schema_serialization_defaults_required=True`. `ToolCallEvent`
   already sets it.
2. With that setting pydantic 2.14 still leaves a field with `exclude_if` optional
   (`GenerateJsonSchema.field_is_required`). So "required" becomes exactly "every answer carries it",
   and "optional" means "the engine may omit it".
3. The setting changes only the serialization-mode JSON schema. Validation, request bodies and agent
   tool schemas (`model_json_schema()` is validation mode) are unchanged; the prompt surface does not
   move.
4. FastAPI writes the OpenAPI document with `exclude_none`, so a `default: null` disappears. A nullable
   `x: str | None = None` field shows no default at all in `openapi.json`. Looking only at the schema,
   you cannot tell "defaulted and always sent" from "omitted when null".
5. REST and SSE answers use pydantic's default dump. Nothing in `maxd.api` dumps with `exclude_none`,
   `exclude_unset` or `exclude_defaults`, except the live socket (`api/live.py`), which is
   `engine/live-schema.json` and out of scope here (see Risks).
6. MaxKit's models are hand-written `Codable` types with synthesized decoding. An optional Swift
   property decodes with `decodeIfPresent`, and a non-optional one requires the key. Nothing generates
   Swift from `openapi.json`; `ApiCompatibilityTests` reads only `info.x-max-api-version`.

## Options

**A. Serialization defaults required on response models (recommended).** A `ResponseModel` base
(`maxd/response_model.py`) carries the setting. A model that already inherits a request spec
(`GoalOut`, `ScheduleOut`) sets the key on its own `model_config`. A guard test walks every model the
routes answer with and fails naming any model with a defaulted field it would publish as optional
(no setting, no `exclude_if`). That catches a response model that forgets the base. (The prototype
regenerated the schema through a patched FastAPI generator instead; see "After the review".) This uses pydantic's public setting; the committed file stays what `app.openapi()` serves, so the
existing drift test keeps working unchanged.

**A′. The same effect from a generator subclass in `generate_openapi.py`.** It needs no model edits,
and the output is byte-identical to A (measured). But it patches FastAPI's private
`fastapi._compat.v2.GenerateJsonSchema` in production tooling, and the committed file would then differ
from `app.openapi()`. Rejected; A uses the same patch only inside the guard test.

**B. FastAPI's separate input and output schemas.** These are already on. Turning them off makes things
worse (responses would use validation mode). Alone, this option changes nothing.

**C. A separate check in the gate, no schema change.** Every added response field that is not required
would read as breaking for the new app unless listed. Finding 4 makes this inexact: an `exclude_if`
field, which the new app must already read as optional because even the new engine omits it, would need
a list entry too. And `openapi.json` would keep claiming `ScheduleOut.timezone` is optional. Rejected.

**D. Behaviour only.** The `decode-fixtures` job already decodes the baseline engine's answers with
HEAD's MaxKit, so it catches this break for every route it captures. But it runs on macOS, after the
engine job, and only for captured routes. It stays as the second line of defence, not the gate.

## Which response fields may be optional for the app

- **A field the engine may omit** (`exclude_if`: `VersionOut.features`, `ScheduleOut.conversation_id`,
  `MessageOut.run_id`, …) stays optional in the schema. Adding one stays compatible: the new app must
  already decode it as optional, because the new engine omits it too.
- **A field the engine always sends but the new app reads as optional.** Capability flags are the case
  that matters: `VersionOut.push_available`, `goal_hierarchy`, `attachment_limits` and task 526's flags.
  Others are `Schedule.blocked`, `consecutiveFailures` and `conversationID`. After A, all of these are
  required in the schema. Adding one is compatible only if the new app decodes it as optional. The gate
  learns that from a MaxKit list, `apps/MaxKit/Sources/MaxKit/Resources/optional-response-fields.json`.
  It has the same shape as `open-response-fields.json` (`field` is the gate's `where`, plus `type`). A
  MaxKit test decodes each listed route's row with the field absent and checks that the row survives
  with the property `nil`; an entry without a row check fails, as in `OpenResponseFieldsTests`.
- **The list comes from HEAD, not the tag.** The pair it excuses is the new app with the old engine,
  and the new app is this checkout. `open-response-fields.json` is the old app's tolerance and comes
  from the tag; the two lists answer opposite pairs.
- **Why not parse the Swift types.** Optionality hides behind custom `init(from:)`, `CodingKeys` and
  wrappers, and the gate never parses Swift (the API version stamp in `openapi.json` exists for the same
  reason). A list proven by a Swift test is the existing pattern.

With task 526: whichever lands second adds the list entries. If 526 lands first, its flags are optional
fields in HEAD. When 530 lands they become required: against a tag that already has them, the
re-baselining rule (next section) covers it, and against one that does not, they are "field added
(required)" and need their list entries. If 530 lands first, 526 lists each flag in the same PR as the
flag. Either way, a capability flag passes only through the list. That is the point: the claim "the app
reads it as optional" then has a test behind it instead of a default on the engine side.

## The stable baseline

Every `stable-*` tag before this change publishes defaulted fields as optional. Compared naively,
HEAD's newly required fields read as "became required", which `required_changed` calls breaking for the
new app.

Measured against `stable-20261214`:

| Comparison (new app / old engine) | breaking |
| --- | --- |
| tag's committed schema vs HEAD's current schema | 0 |
| tag's committed schema vs HEAD with A, no rule | **134** (56 fields across the routes that answer them) |
| tag's own models regenerated with A vs HEAD with A | 0 |
| tag's committed schema vs HEAD with A and the rule below | 0 |

The third row shows that the wire did not change: at the tag, the same 56 fields were always sent. The
tag's models produce the same 56 required fields when regenerated with the setting.

Handling options:

1. **Regenerate the tag's schema in CI** from the tag's source with the setting. This is exact, but it
   needs the tag's locked environment in the engine job, which is too heavy for a test.
2. **A stamp and a transition rule (prototyped, replaced after review).** `generate_openapi.py` writes
   `info.x-max-response-required: "sent"`. While the baseline lacks the stamp and HEAD carries it, a
   response field present in both that goes from optional to required is "became required (always
   sent; the baseline predates marking it)", compatible for both pairs. The rule switches itself off
   once the newest stable tag carries the stamp; after that, optional→required is breaking again for
   the new app, as it should be.
3. **A list of the 56 fields excused once (landed).** Generated, not hand-written, and exact: only
   the measured fields are excused. Its removal step is enforced by a test. The review chose it over
   2, because 2 excused any field going from optional to required while the tag lacked the stamp.

Residual risk of 2, the reason it was replaced: in the window before the first stamped tag, a field the tag omitted (`exclude_if`)
that HEAD now always sends would be excused, and finding 4 means the schema cannot show it. For
`stable-20261214` this is checked: comparing the tag's regenerated schema with HEAD's gives 0
differences. If a new stable tag is cut before this lands, rerun the check: worktree the tag, `uv sync`,
regenerate with the guard's generator, then classify that file against HEAD's.

`accepted-breaking-changes.md` is not involved: nothing is removed, and
`test_committed_schema_removals_are_accepted` only reads removals.

## The openapi.json diff

`uv run python scripts/generate_openapi.py` on the prototype gives `+75 −14` lines, and the file grows
from 172,079 to 173,482 bytes (+0.8%). There are 0 renamed components and 0 `-Input`/`-Output` splits.
The one new `info` key is the stamp. In total 56 response fields across 19 components become required:

| Component | Newly required |
| --- | --- |
| `ScheduleOut` | `approval_mode`, `blocked`, `consecutive_failures`, `cron`, `effort`, `enabled`, `goal_id`, `model`, `needs_desktop`, `provider`, `run_at`, `timezone` |
| `ApprovalOut` | `conversation_id`, `conversation_title`, `decided_credential_kind`, `details`, `icon`, `schedule_id`, `title_args`, `title_key` |
| `ApprovalTitleArgsOut`, `ApprovalTitleArgsEvent` | `app`, `control`, `file`, `goal`, `site` (each) |
| `ApprovalRequestedEvent` | `details`, `icon`, `title_args`, `title_key` |
| `GoalOut` | `parent_id`, `previous_status`, `progress_note`, `status` |
| `VersionOut` | `attachment_limits`, `goal_hierarchy`, `push_available` |
| `Card` | `image`, `price`, `subtitle` |
| `SecretRequestOut` | `conversation_id`, `decided_credential_kind` |
| `ApprovalDetailOut`, `ApprovalDetailEvent` | `sensitive` (each) |
| `CardsItem`, `PageItem`, `QuestionItem` | `fallback` (each) |
| `ErrorEvent`, `MessageFailureOut` | `error_detail` (each) |
| `MessageOut` | `attachments` |
| `QuestionOption` | `description` |
| `SecretResolvedEvent` | `entry_ref` |

After the change, 324 of 392 properties are required.

## The prototype

- `engine/src/maxd/response_model.py`: `ResponseModel` and the stamp. 17 models move to the base, and
  `GoalOut` and `ScheduleOut` set the key themselves.
- `engine/scripts/generate_openapi.py` and `tests/integration/test_openapi.py` write the stamp.
- `tests/support/api_compat_sent.py`: the two rules (a required response field added is breaking for
  the new app unless HEAD's list names it; the re-baselining rule). `Context` carries
  `new_app_optional` and `sent_transition`. `classify` takes the list as an optional argument.
  `api_compat_baseline.new_app_optional_fields` reads it from the checkout; no file yet reads as empty.
- Planted tests in `tests/integration/test_api_compat_sent_fields.py` run against the real tag and
  HEAD's `openapi.json`, through a real pydantic subclass of `VersionOut`:
  - A defaulted field added that the app is not known to read as optional fails exactly one line:
    `breaking (new_app_old_engine): GET /v1/version response 200.planted_flag: field added (required)`.
  - The same field listed as a capability flag passes.
  - An `exclude_if` field passes.
  - Without the stamp, re-baselining reads only as "became required" breaking lines.
- `tests/integration/test_openapi_sent_fields.py` is the guard described under option A.
  `tests/unit/test_response_model.py` and `tests/unit/test_api_compat_sent.py` pin the base and the
  rules on toy schemas.
- Each test was checked to fail without its half of the fix. Removing the setting fails the planted
  field test, the guard, the unit test and the drift test. Removing the transition rule fails the real
  gate with the 134 lines.

Not in the prototype: the MaxKit list and its Swift test (no Swift toolchain on this host), and the
contract text in `engine-api/versions.md`.

## Risks

- **A required field the engine does not send.** A future route that dumps with `exclude_none` or
  builds its own dict would make the schema claim too much. The guard cannot see it; decode fixtures
  can. A landing PR could add a rule: no `exclude_*` dump in `maxd.api` outside the live socket.
- **The live socket** dumps with `exclude_none`, so any of its fields that are null may be missing.
  `live-schema.json` keeps today's semantics, and the same hole stays open for live server messages. A
  separate follow-up should decide whether to drop `exclude_none` there and use the same base.
- **Over-strictness.** A field the engine always sends, which the new app reads as optional but has not
  listed, reads as breaking. The fix is one list entry with its Swift row check.
- **The list is unproven until the Swift test lands.** Until then the file is absent, so every required
  response field added after this lands fails the new-app pair. That is intended. Task 526 must add the
  list and the test, or land after the landing PR adds them.
- **The transition window** (above): checked for the current tag; recheck if a tag is cut first.
- **A private FastAPI name in the guard.** It is used only in a test. An upgrade that renames it fails
  the guard loudly, never silently.
- **Forgetting the base on a new response model** is caught by the guard, which names the model.
- **The old-app pair is unchanged.** "Became required" in a response was already compatible for it.
- **File size.** `tests/support/api_compat.py` was 485 lines on main, already over the 400 limit, and the
  prototype adds 14. `api/responses.py` was 407 and gains 1. The landing PR should split
  `api_compat.py`, for example moving the live walk out.

## Recommendation

Option A with its guard, the HEAD-read optional-fields list for the new app, and the stamp-keyed
re-baselining rule. Evidence: 56 always-sent fields across 19 components become required, for a
+75/−14 line `openapi.json` diff (+0.8%) with no renames. Naive re-baselining would report 134 false
breaking lines; the rule takes that to 0, and the tag's own regenerated schema confirms the wire did not
change. A planted defaulted field fails the gate, and the same field listed as a capability flag passes.

## After the review

The review accepted option A with changes. What changed from the prototype above:

- **Re-baselining is an exact list.** The blanket rule (option 2) let a real break through: making
  `MessageOut.run_id` required, which the tag omits through `exclude_if`, read as compatible. It is
  replaced by option 3. `scripts/generate_rebaselined_fields.py` measured the 134 `where` lines (the
  56 component fields, on every route that answers them) against `stable-20261214` into
  `engine/tests/support/api_compat_rebaselined.json`. The walk resolves `$ref`, so it sees routes,
  not components; the list is in the gate's own `where` terms. `Context.rebaselined` holds the list
  only while the baseline lacks the stamp; nothing else goes from optional to required silently.
  `test_api_compat_rebaseline.py` fails once the newest stable tag carries the stamp (delete the
  list, the module, the script and the context field then), fails when a new unstamped tag appears
  (measure again, after the regenerated-tag check above), and fails on a listed line that no longer
  reads "became required". That happened on 2026-12-15: `stable-20261215` carries the stamp, so the
  list, the module, the script, the context field and that test are deleted. A planted test makes `MessageOut.run_id` required and expects one
  breaking line per route. Cutting a stable tag soon after this lands closes the window.
- **The guard walks models, not a patched generator.** Patching `fastapi._compat.v2` could stop
  applying after an upgrade, and the guard would then pass without checking. `support.response_models`
  collects every model a route answers with (`response_model`, each `responses=` model, so the run
  event union), nested ones included, pydantic models and dataclasses alike, through public fields.
  A second test proves the walk covers the served schema: every object component a response reaches
  must belong to a walked model, or it fails. Removing `ScheduleOut`'s setting fails the guard
  naming its 12 fields.
- **MaxKit ships the list.** `optional-response-fields.json` shipped as `[]` (entries since: see "After merging main"), with
  `OptionalResponseFieldsTests`: each entry needs a row check that decodes the route's own model
  without the field and finds the property nil; an entry without one fails. The gate reads the list
  from the checkout and refuses an entry outside a response.
- **`required_changed` reads the list too.** A field the new app reads as optional may become
  required, as it may be added.
- **No response model in a request body.** A test fails if a model with the setting is read from a
  request body, and if any component is split into `-Input`/`-Output`.
- **Line limits.** The schema walk moved from `tests/support/api_compat.py` to `api_compat_walk.py`,
  and the approval run events from `api/responses.py` to `api/approval_events.py`.

`openapi.json`, `live-schema.json` and the prompt surface regenerate unchanged by these changes.

## After merging main

Main added defaulted response fields after `stable-20261214`, and the gate read four lines as
"field added (required)" for the new app with the old engine. Main also added two response models on
`BaseModel`, `TeachState` (the browser teach routes) and `ActivityItemOut`, and the guard named them;
both now derive from `ResponseModel`. That made `GET /v1/activity 200[].can_resume` a fifth line (the
teach routes are new since the tag, so compatible). Each line is now a list entry with its row check;
nothing else was loosened.

- **`ApprovalDetail.kind`** (task 424), on `GET /v1/approvals`, the decision answer and the
  `approval_requested` run event. All three decode `details[]` through MaxKit's `ApprovalDetail`,
  whose `kind` is `decodeIfPresent` and reads nil from an older engine. One check per route decodes
  a detail without `kind` and finds it nil.
- **`can_resume`** (task 491), on `MessageFailureOut` (the messages route) and `ActivityItemOut`
  (`GET /v1/activity`). MaxKit now reads both with `decodeIfPresent(...) ?? false`, so the old
  engine's answer without the key decodes as false; each check decodes the row without the key.
- **`refusal`** (task 387), on `ActivityItemOut` (`GET /v1/activity`), added with a default after
  `stable-20261214`. MaxKit's `ActivityItem.refusal` is `decodeIfPresent` and reads nil from an older
  engine; the activity check decodes a row without it. `ActivityRefusalOut` and the
  `step_refused` run event (moved to `api/approval_events.py` beside the approval events, keeping
  `api/responses.py` under the line limit) derive from `ResponseModel`; the event is a new union
  member, which the old app skips.
- **`outcome` and `narrative`** (task 539), on `ActivityItemOut` (`GET /v1/activity`), both optional
  strings added after `stable-20261214`. MaxKit's `ActivityItem` reads both with `decodeIfPresent` and
  gets nil from an older engine; the activity check decodes a row without them and finds both nil.
- **`full_disk_access`** (task 611), on `GET /v1/permissions`, added after `stable-20261214` with a
  default on the `Permissions` dataclass, which the guard named; the default is gone, since the engine
  always sends it. MaxKit's `Permissions.fullDiskAccess` is optional and reads nil from an older engine;
  one check decodes the report without it.
- **`title_args.entry` and `title_args.username`** (#516), on the same three approval answers as
  `details[].kind`. MaxKit's `ApprovalTitleArgs` has no property for either and its decoder reads only
  the keys it knows, so one check decodes title arguments without them and compares the value.
- **`hook_enabled`** (task 345), on every route that answers a `ScheduleOut`: the schedule list and
  detail, create, edit and the Claude-hook switch. MaxKit's `Schedule` has no property for it, so the
  old engine's answer without it cannot break the app; one check decodes a schedule without the key.
