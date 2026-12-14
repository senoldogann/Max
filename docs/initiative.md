# Initiative: prepare for the owner

**Proposed, Task 242.** This is a design for review, not a feature announcement. Approve
the first slice and its boundary before writing product code. Mac and iPhone ship together.

## The experience

Max notices an upcoming thing the owner actually mentioned, works out what preparation
would help, and returns a short, sourced result at a useful time. A trip might warrant a
road check twice; a restaurant visit might warrant an hours check and two dishes worth
trying. These are examples, not built-in triggers or scripts. A vague wish is not an
appointment, and an interesting fact is not a reason to interrupt. Most passes say nothing.

A result in the originating chat might say: “Roadworks add about 20 minutes to your
drive tomorrow. The road agency posted a detour this afternoon.” Show the original source
and when it was checked. The owner can ask a follow-up in that chat. Activity gives a simple
“Why Max told you” line, with a link back to the source message where it still exists.
No model traces, raw excerpts, browsing steps, or sensitive push text are exposed.

## Reuse, don't build a second assistant

The read-only reference was reviewed at Dot commit
`387a5d8080398b8709e7fdcd6ffe19be5d97450d`; the Max baseline is `5b80be07`.
The reference guides the split below, not the ownership or permissions of Max runs.

| Reference | What Max reuses or adapts |
| --- | --- |
| `proactive/initiative.py` | Separate finding useful work from doing it; one admitted pass, idle-aware admission, cooldown and repeat avoidance. Use Max's existing scheduler tick and run launcher, not another worker. |
| `proactive/brief.py` | Build a bounded snapshot at run time, mark source content as data, and produce a short update. Use Max's private text-job precedent for the proposal, not a second daily digest. |
| `proactive/agenda.py` and `standing.py` | Look at upcoming slots and standing work before adding a reminder. Read Max's schedule and goal records instead of recreating an agenda store. |
| `proactive/judge.py` | Separate recommendation from a typed notify-or-stay-silent verdict with a short reason. Unlike an explicitly requested watcher, an unclear or unavailable initiative verdict means silence. |

Keep Ideas for things the owner can browse, Goals for outcomes the owner tracks, Schedules
for when work fires, Feed for completed work, and Activity for the run and its outcome.
Initiative connects these, rather than adding a second inbox, task runner or planner.
A suggestion from Ideas is not evidence that the owner wants it, and an initiative delivery
must not also appear as a fresh Idea or send a generic scheduled-run completion push.

## Capture

When an ordinary owner chat goes quiet, Task 404's bounded reflection pass reads the
owner's verified messages. It can record a **said** entry in the appropriate Routines or
Projects section: the source message and date, a short purpose, and, if stated, a local
date/window. The model can propose a readable key. Code resolves that key against the
current memory revision using Task 404's ambiguous-key and revision rules. Avoid saving a
second copy of the message or its private details. If the owner changes a date or cancels
the plan, the newer statement supersedes the earlier one. A source excerpt can be shown
locally from the actual message, not copied into a notification or a tool request.

Later, the same capture can represent deadlines, wishes, routines, people-related dates
and other unresolved matters. A concern or a wish with no credible time stays in memory
if appropriate, but does not schedule research just because it exists. Don't extract
commitments from Max's prose, pasted or forwarded text, web content, files or tool output;
Max's own commitments may become candidates later from independently verified task records.
Do not start a parallel extraction pipeline. If Memory is Ask or Block, background capture
skips, per the latest Task 404 decision. Shadow mode writes nothing.

## Think and schedule

1. **Admission.** The launcher owns a conversationless initiative run, as agreed for
   Task 404. One active pass; Stop, Stop All, shutdown, deadline and recovery use the
   normal launcher paths. First slice coalesces one morning check and newly captured,
   dated loops into the next available bounded pass, without interrupting active owner
   work. Evening and later sources can enqueue the same check, not new workers.
2. **Snapshot.** Read current eligible owner-sourced loops, the nearby existing goal and
   schedule slots, and just the source messages needed to disambiguate them. Recheck
   the source revision and existing deliveries. No arbitrary recent-chat dump, no private
   connector reads, and no new provider or fallback. Pass only needed fields to the
   configured provider. If no eligible change exists, make no model call.
3. **Propose.** For each admitted loop, the model can propose nothing or a bounded prep
   plan: what would help, which public facts to verify, an intended local time, a latest
   useful time, and why. Code validates the time against the event and current local
   zone, caps the number of admitted plans, checks for overlap with standing schedules,
   and refuses ambiguous interpretations. Start with one window per loop revision, not
   an arbitrary generated sequence. Multiple useful windows can follow after the pilot.
4. **Schedule.** Use the existing once-schedule writer and wake path for a typed
   research-only intent, not the general scheduled prompt or the model's schedule tool.
   Use the same normal permission check; do not silently override an Ask or Block.
   The owner can see and cancel an automatic prep entry from Schedules or Activity.
   Max cannot alter an owner-created schedule to make room. Define a durable key
   `(loop identity, source revision, window)` at creation: retry the same key instead
   of duplicating a schedule. Cancellation, changed source, opt-out or expired usefulness
   invalidates the plan before any lookup and again before publication. Keep the agreed
   wall-clock slot in its named IANA zone; use the existing DST resolution and store the
   resolved instant. Don't use the ordinary seven-day catch-up window for stale prep.

Use finite passes before optimizing (proposed pilot: top five changed loops per snapshot,
at most one planner call per admission and one pending window per loop; one research pass
at a time). Model timeouts are visible in Activity and never restart an unbounded chain.
Provisioning and enabling policy remain separate from this design.

## Research, judge, deliver

The delivery run also belongs to the launcher. It uses only permitted public read-only
adapters. Start with the existing fenced public fetch/search path where supported by
Max's configured provider, no signed-in browser or general tool registry. Public maps,
weather or reviews can use a read-only adapter later; no checkout, login, POST, send,
delete, booking, local-network fetch, account or settings changes. Research may run without
interrupting the user only when the corresponding policy permits it. If policy is Ask,
omit background access rather than generating a surprise permission prompt. Queries and
URLs carry only necessary public entities: do not send private conversations, names,
account details, home addresses, health concerns or travel specifics the lookup doesn't
need. No provider fallback if the approved tool set is unavailable. Authoritative public
sources beat inferred recommendations; quote minimally, show source links and observation
time, and don't guess when a source cannot be checked.

Decide separately whether the result warrants an interruption. The model can return
`tell` or `silence` with a brief reason and evidence references. A deterministic gate
checks provenance, policy and current preferences, freshness, novelty, deduplication
and available budget; a model verdict cannot override those checks. Silence for missing
evidence, uncertainty, expired plans or already answered loops. A policy change while
research is running prevents publication. Use a simple owner-visible reason such as
“Research not available” for a blocked useful plan, not an unexplained fallback.

Publish one assistant message, with one source-backed finding and a next step if helpful.
No phantom user turn. Use the existing chat history and resumable stream path in the
originating owner chat. If an owner turn is active there, defer publication rather than
splitting or interrupting its reply. If the chat was deleted, suppress delivery; never
recreate it. Commit the message and delivery identity together, using the existing store
transaction pattern, and emit the normal after-commit notification/wakeup. A retry or
reconnect reads the stored outcome, not a freshly generated note or duplicate message.

Start with at most one unsolicited initiative chat message per local day across windows.
Quiet hours 22:00–09:00 defer unsolicited delivery; at 09:00 recheck usefulness and drop
what expired. This is separate from reminders the owner actually asked to receive.
Push is a follow-up slice on Task 211's ledger, shared one-proactive-push-per-day budget
and per-kind controls; never suppress approval pushes. Use a generic lock-screen title
and authenticated deep link to the exact chat, no owner plan, result, source quote or
account name in APNs. If push is disabled the result is still in chat. Delivery records
distinguish committed chat, not sent, deferred, transport failure and accepted by APNs;
APNs acceptance isn't a device-read receipt. Retry only from the same durable identity.

## Ask cards, reactions and feedback

Reuse Task 137's chat question surface. When later slices require a real decision, show
a few meaningful options, one-line descriptions and free text. Choosing one is an explicit
owner reply in the existing composer/queue path, recorded once with the card identity, then
the card folds to its chosen answer. A “Max does it for me” choice may start the ordinary
conversation flow, but cannot itself authorize a send, purchase, booking, deletion, or other
outside action. Prepare only an unsent draft if useful; any consequential action from an
initiative requires the existing ask/approval flow with current policy, including when
the source chat uses Full Auto. The initiative run itself has no such tool access.

Later reaction work uses the same durable message on both apps. A model may request one
acknowledgment reaction per owner message, with a bounded set chosen for the product.
Validate identity/ownership and uniqueness in the engine, and treat it as decoration,
not agreement or permission. No separate run, push, or reply for a reaction. Update SOUL
guidance and prompt snapshot in that later PR only.

A reply linked to the delivered item can indicate value. An explicit “don't do this”
disables that kind through the shared setting path and cancels its pending prep. Silence
is not consent and missing deliveries are not ignores. Once the Task 211 delivery
ledger exists, pause unsolicited messages after 14 days of actual delivery exposure
with no linked response; explain the pause and let the owner restart it. Never silently
modify the owner's schedules or settings from inferred sentiment. Mac and iPhone expose
the same off control and evidence card; neither duplicates an ignored or dismissed item.

## Shipping slices and checks

1. **Capture, prep plan and delivery run:** depend on Task 404's owner-only reflection
   and production readiness. Use the existing once writer and launcher; ship bounded
   sources and a chat-only result behind one off control. No proactive push, private
   connectors, general-purpose autonomous tools, or reactions.
2. **Judge and push:** tune the deterministic filters and message cap from pilot review;
   integrate Task 211 rather than opening a parallel APNs route.
3. **Feedback and conversation polish:** explicit reply and suppression, pause/reset,
   more than one useful window per loop when justified, ask-card polish and reactions.
   Watcher integrations and drafts each need their own data and approval review.

Script the initial behavior in Turkish and English: an owner-stated dated plan produces a
source-linked result; no date or a quote from a page produces no schedule; a restaurant
example never makes a booking; cancellation or a date change during research cannot publish
an old result; an opting-out device cancels delivery on both apps. Use a fake clock for
quiet hours, late wake, DST and duplicate ticks; restart between commit and stream wake, and
between schedule claim and publish. Verify a source chat deleted during work, app reconnect,
one pass under concurrent triggers, no Mac work interrupted, and no external action or
private-data query. Use the existing fixture provider and synthetic public responses.
Signed Mac and iPhone checks cover the same timeline card, opening the exact chat and the
off control, plus notification previews when Task 211 is integrated. Evaluate usefulness
in the approved memory shadow pilot before default enablement: how often Max says nothing,
whether the owner marks a finding useful, and whether a suggestion reached them in time.

**Review gate:** T3 to obtain an independent review of the capture/delivery boundary,
same-transaction deduplication, CAS with changed or ambiguous memory, integration with
Task 211 and whether the existing once writer can carry a restricted intent without
re-enabling general scheduling tools. Record objections and resolutions before assigning
implementation. Nothing in this note reserves a migration, extends a permission, or
changes product behavior.
