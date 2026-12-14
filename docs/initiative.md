# Initiative: prepare for the owner

**Proposed, Task 242, revised after review-480.** This is a design, not an enabled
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

Task 404 admits only verified owner messages from an ordinary chat. At quiet-chat
reflection, a clear upcoming plan can create or update a **said** entry under Routines or
Projects, with the source message and a date or bounded window. The same reflection may
propose one prep time with a latest-useful deadline and one public thing to verify.
Validate the proposal and actual source provenance before registering the plan. Follow
404's readable-key, ambiguous-key, revision and shadow rules. Skip under Memory Ask or
Block; no shadow-mode writes or research. No inferred dates, page or file text, Max's own
replies or quoted third-party requests. Don't generate a second reminder from an existing
equivalent owner schedule. If the owner corrects the date, retire the earlier revision.
If extraction or permission is uncertain, make no plan and do not interrupt to find out.

Keep a source pointer and revision, not a copy of the message. Use the named IANA zone
from the confirmed plan; if absent use the configured owner zone at capture. Resolve DST
using the existing local-time rule. No guessing a date, time or zone. Bound plan count
and use one initiative run at a time, independently of scheduled jobs. Coalesce reminders
for the same source revision, then process due plans only when the launcher can admit one
without displacing interactive work. No model call for an empty queue.

## Durable plans, deliveries and compatibility

Two internal SQLite tables, with a migration chosen at landing:

- `initiative_plans`: immutable plan ID, typed source identity (owner conversation,
  message and revision), the memory identifier/revision, a bounded public query intent,
  due time UTC, IANA zone and latest useful instant, epoch, state and optional launcher
  run ID. Unique source/window identity prevents duplicate plans; also suppress when
  equivalent work is already queued. States are pending, claimed, completed, expired
  or cancelled. Sources that are edited, forgotten or deleted invalidate pending work.
- `initiative_deliveries`: one delivery record per plan with the current run identity
  and outcome: silent, deferred, blocked/failed or delivered. Store reason codes, short reviewed
  evidence references, local delivery-day key and the committed chat message ID when
  applicable. The send quota counts committed messages only. The store enforces at most
  one delivered record for the configured local day and at most one assistant message
  per plan. A defer is nonterminal: update that record on recheck or expiry. Keep an
  audit reason for suppression without storing duplicate draft messages.

The initiating assistant result is a normal owner-chat assistant message, never a fake
user turn. In one transaction check the plan epoch and current source, destination chat,
permissions, delivery budget and idempotency key, then insert both the assistant message
and its delivery reference. Check for an active owner turn and defer rather than inserting
in the middle. If the source chat is gone, cancel instead of recreating it. Existing
chat sync sees only the committed message; it must not start another owner run. After an
interruption between claim and publish, recover a plan only if its source/policy and
usefulness still hold and no result was committed; reuse the same key. If interrupted
after commit, reconnect reads the existing message. Never claim exactly-once execution
of an external lookup; the guarantee is at most one committed message.

**Old apps.** The current `runs.conversation_id` is NOT NULL
(`store/migrations.py`), and MaxKit `ActivityItem` and `ActiveRun` require a String.
Task 404's migration must make that run field nullable and give these runs an engine kind;
share its schema change rather than reserving or duplicating a migration. Audit every
run query. Keep existing API 3 Activity, active-run, history, run detail and stop response
shapes unchanged: never serialize a null conversation ID into these old shapes. Filter
engine-only rows from old enumerations and old detail routes; never substitute an empty ID
or create a shadow chat. Stop Everything still includes them server-side. Add an additive
capability and dedicated, typed initiative status/recent-outcome read model for new
clients. New apps show the Initiative section only when the daemon advertises it; old
apps continue to see ordinary chat messages and receive no initiative-specific payload.
Test actual old decoders against a database containing a conversationless run before
enablement. Run migration/rollback and upgrade checks on a throwaway store.

## Research and delivery

The launcher starts a conversationless, time-bounded preparation job. Give it a dedicated
per-run MCP endpoint, like memory tidy, with **WebSearch and one typed verdict tool only**.
No `web_fetch`, general HTTP GET, browser, shell, files, memory writer, private connector,
account or write tool. Reject its run token on the general endpoint. Use a configured
provider that can be restricted to that endpoint; if it cannot be constrained, skip with
a reason. No provider fallback or unbounded retries. Use fixture search and providers
in CI, not accounts, private histories or paid calls.

The code admits a bounded public query derived from allowed public entities in the prep
plan. The lookup takes a plan/query identifier, not arbitrary supplied text or URLs;
the adapter uses only the validated terms. Don't pass owner quotes, home addresses,
contact details, private plans or sensitive facts through the search interface. Window
or location details that aren't public or necessary never leave the daemon. Search
output is fenced untrusted data. A result cannot add tools, modify its plan, authorize
another query or enter memory. Limit calls and result size; sources get stable IDs in
this run. WebSearch must obey current policy; on Ask or Block no unsolicited prompt or
tool call. Recheck before publishing.

The same job issues one typed verdict, with publish/silence, one short factual finding,
a short reason, and evidence IDs. No separate judge model call. Code verifies the
verdict and references against returned evidence and builds the message with its own
template and validated source links/times; missing evidence or conflicting material
means silence. Only source links carried by accepted search results can be shown, and
none are fetched by the job. The finding and source excerpt are sanitized as display
data; fence them as untrusted when the result enters later model history. Neither the
verdict nor a result can set flags or authorize outside action. Human-readable reasons
in Activity are bounded and omit raw private context or tool traces.

### Pure policy rules and cancellation

These rules have injectable time and policy inputs and no I/O. Use the daemon's configured
owner zone, not the viewing phone's zone. The durable write repeats the final check under
the store transaction. Define the decisions now, test as pure functions in implementation:

| Check | Result |
| --- | --- |
| Source invalid, epoch obsolete, feature off, relevant policy no longer permits, or target chat gone | Cancel; no further lookup or publish. |
| Now at or after latest useful instant | Expire; no catch-up or “sorry it was late” message. |
| Local time before 09:00 or at/after 22:00 | Defer to next permissible 09:00 only if that instant precedes expiry. |
| Local day already has one committed initiative message | Defer to next local day at 09:00 only if still useful; otherwise expire. |
| Owner chat has an active turn, or another initiative job owns capacity | Queue or defer within the same deadline; don't displace or interrupt. |
| 09:00 through before 22:00, no prior commit, valid plan, current policy and useful result | Eligible; publish at most once using the existing plan identity. |

Use the same quiet window for initiating unsolicited research and publishing its result.
For instance 08:59 defers, 09:00 is eligible, 22:00 is not, and a plan expiring right at
09:00 is dropped. Evaluate the rule again after sleep or restart; a deferred result must
still be fresh. Convert local boundaries using the existing IANA/DST helper, not a
fixed 24-hour duration. If the owner zone changes, retain the event's named zone for
its due instant and use current configured owner-zone policy at delivery; an unreadable
zone refuses publication. An atomic local-day constraint prevents two concurrent
publishers both spending the same allowance.

The off switch and Stop Everything both invalidate the pending generation atomically,
cancel its pending plans and stop active initiative runs through the launcher. A late
reflector, queue callback or search completion from that generation is ignored. Off
persists and prevents future plans; Stop Everything does not change the setting, but a
new plan afterwards needs a fresh owner-originated update, not a retry of cancelled
work. No initiative-specific approval, payment or notification behavior changes.

## Mac and iPhone: slice 1

| Surface | Mac | iPhone |
| --- | --- | --- |
| Chat | The normal chat column receives a short assistant message with one or two sources. | Same message and sources in the existing transcript; no new tab or unsolicited push. |
| Activity | A small Initiative group: planned, checked, shared, expired or stopped, with one “why” line. Use the existing inspector layout. | The existing Activity screen gets the same rows and explanations. |
| Settings | One Initiative switch in General, with a line explaining what turns off. | The same switch and wording in General. Older daemon hides it. |

Illustrative texts and layout, not new navigation:

```text
Mac  ·  Chat                              Activity
┌─────────────────────────────────────┐   ┌────────────────────────┐
│ Tomorrow's roadworks add 20 min.   │   │ Initiative             │
│ Source: Road agency · 17:20         │   │ Shared · road check    │
│                                     │   │ Why: you travel Fri.  │
└─────────────────────────────────────┘   └────────────────────────┘

iPhone  ·  Chat                        Settings > General
┌──────────────────────┐               ┌──────────────────────────┐
│ Tomorrow's roadworks │               │ Initiative        [on]  │
│ add 20 min.          │               │ Prepare for plans I     │
│ Road agency · 17:20 │               │ mention in chat.        │
└──────────────────────┘               └──────────────────────────┘
```

Later, Task 211 owns push and its delivery budget, generic lock-screen text, pause and
quiet-hours controls. Reuse Task 137 for asking a real question, not permission to act.
Reactions are acknowledgments on the same message and never count as approval.
Neither is a slice 1 dependency; decide downstream scope after real use.

## Checks and review gate

Script English and Turkish owner-stated dated plans, vague time, changed/cancelled or
deleted source, Ask/Block, no new tools via the endpoint, wrong token, search/provider
unavailable, stale/unsupported evidence and content that stays fenced. Assert that an
untrusted quotation creates no plan, a query carries only approved public terms and
a recommendation cannot make a reservation. With a fake clock and throwaway SQLite,
exercise 08:59/09:00/22:00, DST and zone change, one-per-day contention, restarts on
each side of message commit, Stop Everything during search, off from the other device
and late callbacks. Test that owner schedule capacity stays identical, no synthetic
user message or leaked push is emitted, and old Mac/iPhone API 3 decoders still work.
Native tests on both apps cover the same Chat, Activity and off control before release.

Before coding, independent reviewers should check the old-client projection and
cancellation transaction, exact data admitted to WebSearch, no memory re-ingestion,
and usefulness at realistic times. Task 404's approved shadow and evaluation gate stays
in place. No deploy or enablement implied by approval of this note.
