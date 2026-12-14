# Initiative: prepare for the owner

**Proposed, Task 242, revised after round 3 of PR #480.** This is a design, not an enabled
feature. T3 approves the revised design before product code. Mac and iPhone ship together.

## The experience and the first slice

Max notices a dated plan the owner actually mentioned, plans one useful preparation
check, and returns a short, sourced result at a useful time. A road check before a trip
or an opening-hours check before a visit are examples, not rules. A vague wish is not an
appointment. No credible result, no message.

Task 404's owner-only reflection and conversationless launcher are **hard dependencies**.
Ship one path first: dated owner statement → one bounded plan → one public search run →
zero or one original-chat message. No morning or evening sweep, independent judge model
call, maps/reviews adapter, general fetch or browser, Schedules entries, push, deep links,
ask cards or reactions in slice 1. No purchase, booking, send, or other action is available
to the initiative run. Ordinary owner-initiated features keep their current rules.

## Reuse the right parts

Read-only reference: Dot `387a5d8080398b8709e7fdcd6ffe19be5d97450d`; Max design PR
baseline `1b955c15`. Reuse the separation of discovery, admission, action and verdict in
`proactive/initiative.py` and `judge.py`, the small snapshots of `brief.py`, and the idea
of checking standing work in `agenda.py` and `standing.py`. Use existing Max goals and
slots as read-only context. Do not copy the other system's permissive watcher default.

**Do not reuse once schedules.** `store/run_queue.py:_insert_message_and_run` writes a
scheduled user turn; `store/schedule_home.py:resolve_home` can recreate a deleted chat;
`notify/notifier.py` can push the reply's first words; `api/run_launch.py` gives a normal
scheduled job its tools. This would also use one of the owner's 20 schedule slots and
the two-run schedule quota. Reuse the scheduler's wake/clock utilities, launcher
cancellation/recovery, and store transaction style, not its schedule CRUD, due-slot claim,
home allocation, tool registration, quota or completion notifications. No second daemon.

## Capture and plan

Task 404 admits only authenticated owner-authored input from an ordinary chat. The
submitted message is the owner's input for capture even when it contains pasted or
forwarded text or an attachment. Main has no reliable authorship marker within that
input; this is not a guarantee about who originally wrote it. Do not separately read
attachments, resolve their links, or use agent replies, tools or connector outputs as
reflection inputs. A clearly stated dated plan may create or update a **said** entry
with its source and date or bounded window. The same reflection may propose one prep
time and one public thing to verify, subject to the 404 readable-key, ambiguity, revision
and permission rules. A pasted credential or private detail still cannot enter a query.
If the source, date or permission is uncertain, make no plan and do not ask.

A pure `build_initiative_query` accepts only typed, Task 404-approved **said** keys
for named public entity/venue, optional public locality and optional public date.
No free-form query, itinerary, private attendance date or source snippet. The date
is a normalized public fact (such as published roadwork dates), not the timing of the
owner's movements. Fixed serialization checks each field and the final byte budget;
reject unknown keys, unverified public provenance, URLs, contact strings, credential-like
values, addresses, itinerary details or other private facts, even if pasted by the owner.
An entity name that is merely plausible is not evidence that it is public. Read no
attachments or new source text to fill missing fields. Revalidate the proposal and
its approved key revisions in the capture transaction. Invalid input yields a null
query with a typed reason and no plan; never salvage a fragment from a rejected
candidate. The only possible record for the refusal is a pilot row with that null
query and code, no raw candidate text.

Keep a source pointer and revision, not a copy of the message. Use its confirmed IANA
zone or the configured owner zone at capture, with the existing DST resolution; never
infer an ambiguous date or zone. Suppress equivalent schedules and retire superseded
source revisions. Within the approved local Task 404 seven-day shadow pilot, record
bounded would-have-planned time, validated public query (or null), typed verdict and silence
reason in a separate initiative-owned log. Without search, verdict can only describe the
proposal (for example `would_plan` or `silent`), not evidence or a counterfactual
result. No plans, calls, delivery or memory mutations in initiative shadow mode. No
shadow recording on Memory Ask/Block, no raw quotes, private facts, or results. Apply
eligibility to shadow decisions too, and expose its log only to the local pilot. Retain
at most 100 records for seven days, pruning oldest first. Both the evaluation gate
and explicit release approval must pass before exposing the live switch or routes.

`INITIATIVE_RELEASE_ENABLED = False` is a checked-in engine constant; no route,
database flag, or environment variable can turn on the live capability behind it.
The owner can separately start the engine on their Mac with
`MAX_INITIATIVE_SHADOW_PILOT=1` (read once at startup) to allow local, bounded shadow
diagnostics; unset or any other value is off. This cannot advertise capability, mount
live routes, create plans, start a worker, contact the backend, or deliver anything.
With release closed, `initiative` is absent from `/v1/version`, all three Initiative
routes return 404, and no plan queue or worker starts. With shadow also off there are
no Initiative shadow writes. Opening the live capability requires a deliberate release
change, then owner opt-in in the app; the shadow flag never substitutes for either.

## Durable plans, deliveries and compatibility

After Task 404's shared run schema lands, add the following in one initiative migration
using the next free number at landing. Do not duplicate or reserve a migration.

- `initiative_state`: singleton `id = 1`, boolean `enabled` (default false),
  nonnegative `generation` (default 0), and UTC `updated_at`. Initialize it disabled in
  the migration. The rollout gate is separate: before release no capability is advertised
  and no live owner route or worker is reachable. After release the owner must opt in.
- `initiative_plans`: immutable ID, source conversation/message/revision pointer,
  memory key/revision, bounded public query intent, UTC due and deadline, IANA zone,
  global generation, per-plan epoch, persisted claim count, state and unique optional run ID. States: pending,
  claimed, completed, expired or cancelled. Uniqueness on the source/window identity
  coalesces repeats; suppress equivalent existing work, with new revisions superseding
  pending or claimed old ones. Source pointers do not block conversation/message deletion.
- `initiative_deliveries`: one record keyed by plan ID, optional run and committed
  message IDs, outcome (silent, deferred, blocked, failed, delivered), enumerated reason,
  bounded checked source material and check/defer timestamps as needed, and local-day
  key for delivered records. Plan ID is the primary key and non-null message IDs are
  separately unique. The cross-plan delivery quota is `UNIQUE (local_day) WHERE
  outcome = 'delivered'` alone, not plan ID, generation, conversation or zone. Delivered
  rows require a non-null day. Compute that day inside the publish transaction from the
  commit time and the owner's current IANA zone; no rewrite of prior day keys. A contender
  defers or expires and keeps its plan row. Deleting the chat clears only the message
  reference; the delivered outcome and day remain, so the quota is not refunded. Keep only the
  evidence needed to validate a still-fresh deferred result; clear it when resolved or
  expired. A compact `initiative_shadow_log` in the same migration holds pilot rows only.

**Shared Task 404 prerequisite.** In the existing `store/db.py` migration transaction,
create `runs_new` with every column/default/check from the landing schema and the same
conversation FK but nullable `conversation_id`. Add `run_kind TEXT NOT NULL DEFAULT
'conversation'` constrained to `conversation`, `reflection`, `initiative`;
`CHECK ((conversation_id IS NOT NULL) = (run_kind = 'conversation'))`. This is a
storage discriminator; it does not replace watchdog classifications. Existing chat,
schedule, tidy and text jobs with a conversation all remain `conversation`. Copy
all existing values by named columns: `id`, `conversation_id`, `status`, `created_at`,
`finished_at`, `approval_mode`, `provider`, `schedule_id`, `chat_started`,
`prompt_version` and `steered_into`, plus any columns on landing main. Map old rows
to `conversation` and preserve the `steered_into` self-reference. Drop old, rename new to `runs`, and recreate
`runs_status_conversation`, `runs_conversation_created`, and any index or trigger
present in landing main. Preserve inbound FKs from messages, run events, approvals,
other dependent tables and the self-reference; do not rename the old table first.
The existing migration runner disables foreign keys before BEGIN, checks them before
commit and restores enforcement afterward. Upgrade a representative previous stable
database and compare counts, runs/events/messages/approvals and check FK/index state.
Inject a failing migration and assert both data/schema and `user_version` roll back.
A committed schema is not downgraded: old engine refusal and the supported installer
restore path use a pre-upgrade backup, not destructive reverse SQL. The Initiative PR
adds only its own tables after 404; if the landing schema differs, amend the design
and compatibility tests before implementing it.

**API 3 gate.** Add `initiative` to `VERSION_FEATURES` and `EngineFeature.initiative`
when the release gate is open. New routes are device-authenticated and described
below. No changes to existing API 3 payloads. Scope both Activity SQL branches
(`include_running` true and false) and `/v1/runs/active` to conversation rows before
limits. Scope `/v1/runs/{run_id}/events` and single-run stop lookup the same way (404
for internal IDs); any later public run detail follows this projection. Conversation
history, message revisions, queues and delete queries continue to use a real
conversation ID; they never join an internal run into an owner transcript. Audit
approval/secret/live run-ID lookups too: initiative exposes no associated approval,
secret or live session. Internal status, recovery, watchdog, and Stop Everything use
the unfiltered internal store. Never substitute an empty ID or create a synthetic chat.

### Device wire contract

Under `/v1/initiative`, responses are not cacheable. IDs are opaque strings and UTC
times are RFC 3339 strings. Do not expose a run ID, raw query, private title or evidence.

| Request | Successful response |
| --- | --- |
| `GET /status` | 200 `{"enabled":false,"generation":0,"updated_at":"2026-12-14T12:00:00Z","recent":[]}`. `recent` always an array, newest update first, ID tie-break, at most 20. |
| `PUT /enabled` | Request `{"enabled":true,"generation":0,"proof":{"challenge_id":"…","signature":"…"}}`; 200 `{"enabled":true,"generation":1,"updated_at":"2026-12-14T12:01:00Z"}`. Strict boolean and nonnegative generation required; `proof` optional only for a no-op or Off. |
| `POST /plans/{plan_id}/cancel` | Empty request and 204 with no body for a known ID, including a terminal plan. Unknown ID returns 404. |

A recent row is `{"plan_id":"…","state":"claimed","outcome":null,"reason":null,
"due_at":"2026-12-14T12:00:00Z","updated_at":"2026-12-14T12:00:01Z"}`.
State is `pending | claimed | completed | expired | cancelled`. Outcome is null until
an outcome exists, then `silent | deferred | blocked | failed | delivered`.
Reason is null or one of `missing_search_backend | unsupported_provider |
query_rejected | policy_blocked | owner_cancelled | disabled | source_changed |
too_late | quiet_hours | daily_limit | busy | no_evidence | stale_evidence |
search_failed | desktop | timed_out | quota | interrupted`. MaxKit maps these codes
to strings; unknown future codes render a generic reason, never an action.

Gate closed or plan unknown: 404 `{"detail":{"code":"not_found","error":"Not found."}}`
(the closed gate wins before route work). Open gate with missing/invalid/revoked
device credentials: existing 401 device-auth response; per-run tokens are never
device credentials. Missing, invalid or unenrolled proof for enabling a changed value:
403 format as above with code `needs_device_proof`. Stale PUT generation: 409
`initiative_generation_changed` (refetch before retry). Invalid typed input or extra
fields: 422 `invalid_request` in the same envelope, without echoing rejected data.

Enabling expands unsolicited behavior, so only an enrolled device may turn it on.
Use the existing challenge and proof format with new purpose `initiative_enable`,
target `initiative:enabled`, old `off`, new `on` and revision set to the current
Initiative generation. Verify device, challenge and exact generation, consume and
apply in one transaction. Off and no-ops need no proof; cancelling a plan uses
device authentication only. Neither endpoint writes `permission_policy` or changes
a chat/schedule mode. If proof is unavailable the apps keep Off, and never retry with
a weaker path.

**Result.** In one transaction check the plan epoch and generation, source and destination,
permission, expiry, daily budget and an idle owner chat; insert a plain-text assistant
message and the delivery reference. Keep `messages.kind` and `messages.run_id` null;
never send an unknown message kind to an old app. Payload: one short factual sentence
and up to two validated public source labels/HTTPS links with check time, no serialized
verdict. The history builder identifies this message by the committed delivery join on
message ID (retain the linkage while the message exists). Carry the typed
`initiative_untrusted` bit through the store message projection into
`agent/history.py:HistoryTurn` and `build_history`, including chat, scheduled and
steering/retry builders that consume that history. Render it as escaped, fenced data.
Folding keeps a separate typed entry in the stored summary: source message ID and
bounded evidence, never interpolated into an ordinary assistant line. Decode the
legacy summary as existing ordinary lines; in the new versioned internal format,
the renderer re-fences every initiative entry on each read and drops entries whose
source message/linkage is gone. Bounds evict whole typed entries, not fence markers
or part of their data. No provider or API can create that marker from message text.
The stored result never becomes new owner input for reflection or a runnable tool result. If the chat is gone, cancel instead
of recreating it; if busy, defer. Restart may retry public work once per still-valid
claim only if useful and uncommitted; after commit reconnect reads the existing
message. There is no exactly-once promise for the lookup, only for the committed result.

## Research and delivery

The launcher owns `start_initiative_run(plan)`. Call `refuse_when_closing()` first,
then in one store transaction verify enabled/generation, source, permission, deadline
and one-slot capacity, insert a run with kind `initiative` and no conversation or user
message, and mark the plan claimed with its run ID. Register and spawn with the explicit
`initiative` watchdog kind; reconcile a failed spawn without opening a chat or taking
schedule capacity. A durable claim with no live task after restart is reconciled from
its terminal/claim state before any new work. All finalization paths revoke the run
token. The initiative executor has its own terminal branch: no push, no desktop-blocked
notice, no schedule accounting or callbacks into ordinary chat for blocked, failed,
timed-out or quota outcomes. It is not enough to rely on a caller's visibility flag.

Extend `RunLauncher._task_done` to release initiative capacity and wake the plan queue
after a real terminal transition (or hand off to the stop finalizer if cancellation
owns it), without calling `advances.advance` on a null chat or affecting the scheduled
queue. Extend `RunStopper._finalize` to use the internal lookup, await the old task, write
one terminal event and reconcile/wake the initiative plan by epoch; never call chat
advance or schedule timeout hooks for this kind. Preserve existing shutdown and single
terminal writer semantics. Cancellation or timeout after a natural finish cannot
overwrite a committed result, and a late result cannot undo a persisted cancellation.

Put non-run rechecks, defers and restart reconciliation in a launcher-owned
`InitiativeCoordinator`, not detached callbacks. Start it only with the release gate
open. At lifespan startup reconcile interrupted claims, cancellation and pending
fresh results before `resume_queue()`; reconciliation updates durable state but
doesn't perform research or publish before the queues resume. The coordinator owns
one event/deadline worker. Every admitted claim/publication is a registered child
(similar to `_stop_alls`), calls `refuse_when_closing()` under the launcher admission
gate before dispatch, and retains epoch, generation, and policy checks in the store.
At `close()`, set closing first, cancel and await waits/workers, and drain the
registered children and stop finalizers. A final SQLite write already entered is
shielded and joined as a registered child until commit or rollback; close does not
permit a new claim or publish and never returns while a final write can still land.
A deferred verdict survives via its plan/delivery rows, not a sleeping task or a
repeat provider call. Recheck its destination, generation, freshness and quota on wake.

Only Max-owned `initiative_search(plan_id, query_id)` and one typed verdict tool are
served on a dedicated per-run MCP endpoint. Disable the CLI's built-in WebSearch for
this run: Max cannot see or validate its queries or results. Slice 1 supports only
`claude-subscription` with that exact tool set and no model fallback; `opencode-go`
and any other unsupported provider refuse with `unsupported_provider`. The general
endpoint rejects this token. The plan/query ID selects validated, stored public terms;
any terms echoed by the client must match exactly and cannot change the outbound
query. No private source text, schedules, home addresses, contact data, raw URLs,
general fetch, browser, shell, files, memory write or connector. Pass search responses
back as fenced untrusted data with run-local source IDs. Neither a source nor a verdict
can add queries, change permissions, authorize another action or enter memory.

Use a pure unsolicited policy predicate that is true only when effective
`web_browsing` equals `allow` under the current policy and applicable mode. Ask and
Block both skip, without an approval card. Do not reuse `allows_web_search`, which
admits Ask for the provider's general path. Recheck at claim, actual lookup and commit;
a changed decision cancels the plan. A Max-owned adapter calls only the fixed
[Brave Search Web API](https://api-dashboard.search.brave.com/api-reference/web/search/post)
endpoint, using the validated public terms and a bounded result count in its payload.
No follow-up endpoints, redirects, result-link fetches, raw response logging or
fallback. Enforce compressed and decoded byte bounds before extraction, and fence
the selected source fields before they reach the model. The only credential is read
through the Mac engine's Keychain seam (service `Max`, account `brave-search`),
used only in the adapter's authentication header, never in URLs, logs, the repository,
client or CLI environment. A missing/unusable key means do not plan, no lookup;
emit `missing_search_backend` once per unavailable period. If it disappears before
execution, fail closed. No auto-provisioning or credentials in fixtures.

One typed publish/silence verdict references returned evidence IDs and a bounded
finding; no separate judge model call. Code validates membership, source labels,
public HTTPS links and times, and renders the message from a fixed template.
Unsupported/conflicting facts or stale evidence produce silence. Sanitize for display
and fence again in subsequent model history. Activity shows one typed, localized reason,
never raw tool traces or private source data. Tests use an inert provider and search fixture,
not real accounts, private histories or paid calls.

### Pure policy rules and cancellation

Pure admission, lookup, freshness, deferral and publication predicates take a clock,
policy and persisted state. Durable writes repeat applicable checks in the transaction.
Use these slice 1 constants; no configuration UI for them:

| Constant | Value and behavior |
| --- | --- |
| `INITIATIVE_MAX_PENDING_PLANS` | 12 distinct pending plans. Prune expired/invalid and coalesce an existing key first; if full refuse the new distinct plan, do not evict valid work. |
| `INITIATIVE_MAX_CONCURRENT_RUNS` | 1, independent of the two scheduled slots; defer during active owner chat work. |
| `INITIATIVE_RUN_LIMIT_MINUTES` | 2 in `run_limits.py` and its watchdog; also stop querying at the earlier plan deadline. |
| `INITIATIVE_MAX_SEARCH_CALLS` / `INITIATIVE_MAX_QUERY_BYTES` | 1 outbound request per claim / 160 UTF-8 bytes of validated public terms. No provider retry. |
| `INITIATIVE_MAX_RECOVERY_RECLAIMS` | 1 restart reclaim, persisted per plan; zero after terminal failure or cancellation. |
| `INITIATIVE_MAX_RESULT_BYTES` / `INITIATIVE_MAX_SOURCES` | 8 KiB total accepted search output / 2 source IDs. Oversize or uncheckable evidence stays silent. |
| `INITIATIVE_MAX_FINDING_CHARS` | 240 characters for the factual sentence; source labels/links come only from the validated evidence. |
| `INITIATIVE_MAX_EVIDENCE_AGE_MINUTES` | 60; expiry is the earlier of checked time + 60 minutes and plan deadline. Deferred results do not re-search when stale. |
| `INITIATIVE_MAX_DELIVERIES_PER_LOCAL_DAY` | 1 committed message, using configured owner zone at delivery. |
| `INITIATIVE_QUIET_START` / `INITIATIVE_QUIET_END` | 22:00 inclusive / 09:00 exclusive, local; no unsolicited search or publish. |
| `INITIATIVE_RECENT_LIMIT` / `INITIATIVE_SHADOW_LIMIT` / `INITIATIVE_SHADOW_DAYS` | 20 Activity outcomes / 100 shadow records / 7 retention days. |

Invalid source, obsolete generation/epoch, missing chat, off or revoked policy cancels.
Now at or after the plan deadline expires. Quiet hours or a used daily allowance defer
to the next local 09:00 only when it strictly precedes both relevant deadlines; a busy
chat or occupied initiative slot waits for an eligible wake inside the same limits.
An invalid zone fails closed. Use the existing IANA/DST helper, not a fixed 24 hours.
After sleep, restart or deferral rerun the full predicate, including evidence age.
Check both zone changes and concurrent day claims with a fake clock.

Cancel is idempotent (204 for any known plan, including settled; 404 for unknown).
In a transaction mark pending or claimed/running plans cancelled and increment their
epoch. For a claimed plan use its committed run ID to request interrupted stop through
the launcher after commit. A known delivered message is not retracted. If another
device cancels or a restart intervenes before stop, recovery reconciles the cancelled
claim; old-epoch callbacks can clean up their own resources but cannot update the plan
or publish. Source edit/delete invalidation uses the same cancellation path.

On a changed toggle, update enabled, generation and updated_at in one transaction
and invalidate old pending/claimed plans. Stop identified active runs through the
launcher after commit; previous-generation callbacks cannot publish during that gap.
An unchanged value is a no-op. Stop Everything uses the same generation barrier without
changing enabled, including internal runs. Off persists across restart and prevents
future plans; turning on or moving on after Stop Everything requires a new owner
update, not replay of cancelled work. The shadow log cannot turn the feature on.

## Mac and iPhone: slice 1

| Surface | Mac | iPhone |
| --- | --- | --- |
| Chat | The normal chat column receives a short assistant message with one or two sources. | Same message and sources in the existing transcript; no new tab or unsolicited push. |
| Activity | A small Initiative group: planned, checked, shared, expired or stopped, with one “why” line. Show Cancel on pending or active rows in the inspector. | The existing Activity screen gets the same rows, explanations and Cancel action. |
| Settings | One Initiative switch in General, with a line explaining what turns off. | The same switch and wording in General. Older daemon hides it. |

Illustrative texts and layout, not new navigation:

```text
Mac  ·  Chat                              Activity
┌─────────────────────────────────────┐   ┌────────────────────────┐
│ Tomorrow's roadworks add 20 min.   │   │ Initiative             │
│ Source: Road agency · 17:20         │   │ Shared · road check    │
│                                     │   │ Planned · [Cancel]    │
└─────────────────────────────────────┘   └────────────────────────┘

iPhone  ·  Chat                        Settings > General
┌──────────────────────┐               ┌──────────────────────────┐
│ Tomorrow's roadworks │               │ Initiative        [on]  │
│ add 20 min.          │               │ Prepare for plans I     │
│ Road agency · 17:20 │               │ mention in chat.        │
└──────────────────────┘               └──────────────────────────┘
iPhone  ·  Activity > Initiative       Planned · road check  [Cancel]
```

Later, Task 211 owns push and its delivery budget, generic lock-screen text, pause and
quiet-hours controls. Reuse Task 137 for asking a real question, not permission to act.
Reactions are acknowledgments on the same message and never count as approval.
Neither is a slice 1 dependency; decide downstream scope after real use.

## Checks and review gate

- Capture: English and Turkish owner-authored dated/vague input, pasted/forwarded text
  without an authorship guarantee, no automatic attachment read, source edit/delete,
  skipped policy and bounded shadow records; zero shadow plans, live calls and messages.
  English and Turkish fixtures separately cover pasted credentials, private itinerary,
  home address, phone number and email: null query, no plan or outbound call, no raw
  text in the shadow log; approved public fields still form one bounded query.
- Policy/tooling: effective Allow, Ask and Block independent of the general search
  helper, change between claim and lookup/commit, no provider built-in WebSearch, no
  general endpoint or arbitrary queries, output budgets, invalid token, unsupported
  provider, no backend/key refusal, and stale/conflicting evidence with an inert search
  fixture. Cross `HISTORY_BUDGET_CHARS` after a delivery, persist the folded summary,
  then read it in a later chat run and assert evidence still renders fenced and cannot
  reappear as an ordinary assistant line or reflection input.
- With fake time: cap and coalescing, query/byte/time limits, expiry and freshness,
  08:59/09:00/22:00, DST, a zone change across midnight between claim and commit,
  separate capacity and two plans contending for the one day. Delete the winning chat
  and prove that the claimed day is not refunded.
- With throwaway SQLite: cancel pending and searching, from either device, after restart,
  cancellation during finalization, Off and Stop Everything, late epochs, rollback and
  upgrade, shutdown racing both claim and publish, and a deferred result surviving
  restart. Check one committed message on successful publication, zero for blocked,
  desktop, failed, timed_out and quota, a single terminal record per run, and no push,
  blocked-window notice or synthetic turn in any case. Verify schedule limits/counts.
- Replay real old API 3 Mac/iPhone decoders with both Activity modes, active runs,
  old ID lookup, and a delivered plain-text message. Check new Mac/iPhone capability,
  status, cancel and off controls, invalid/replayed/stale proof, and an unsupported
  daemon. Closed gate without pilot: absent feature, three 404s, no queue or writes.
  With only the local shadow switch on: same wire, no queue or calls, bounded pilot
  rows only. Regenerate OpenAPI and test the three exact route shapes and response codes.
  Add Swift MaxKit decode fixtures for empty and populated status, enable response,
  typed errors and empty cancel; verify native UI on both platforms before release.

Before coding, independent reviewers should check the old-client projection and
cancellation transaction, exact data admitted to the Max-owned search, no memory re-ingestion,
and usefulness at realistic times. Task 404's approved shadow and evaluation gate stays
in place. No deploy or enablement implied by approval of this note.
