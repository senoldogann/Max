# Chat live updates: messages from the other device (task 134)

Status: implemented as Option B, the design the lead approved. The
decisions taken at review: the derived token (no writer changes, no
migration); a dedicated `GET /v1/conversations/{id}/change` route
returning `{change_token}`, 404 for a deleted chat, which the client
leaves through the deleted-elsewhere path (`leaveDeletedChat`);
`setForegroundActive(true)` triggers one immediate poll, which also
fixes iOS not refreshing a chat on return to the foreground; baseline
discipline and the dirty flag during the device's own run, as below;
`?after=` is out of scope. This is API 3, additions only. The design
was written against `origin/main` `3f9814d` (after #150 chat queue,
#221 `GET /v1/conversations/{id}`, #225 in-process run wakeups).

As built, three details differ from the options below:

- The token is the message count and newest message rowid plus the
  run total and the queued and running counts, one statement whose
  every part is a covering-index search. Runs only move forward, so
  every insert and transition changes one of those counts.
- `GET /v1/version` lists `conversation_change` in `features`, and a
  device polls only then. An older API 3 engine answers the unknown
  route 404, which must not read as a deleted chat; a required version
  field for this broke new apps against old engines at the contract
  gate, so the capability rides in `features` like `message_edit`.
- No change poll runs while this device follows a reply stream or
  posts a message, since its own run moves the token too. When the
  stream ends with nothing else to follow, the session reads the token
  and messages once. Both apps compare the ordered, accepted messages:
  an edit or Ask again can keep the owner id, replace its run and remove
  later turns without adding a single id. They follow that new run, keep
  local unsent bubbles and leave an equivalent streamed reply in place.
  A local send completed during the read invalidates the snapshot; the
  next poll tries again. A deleted chat (404 `conversation not found`) leaves
  through `leaveDeletedChat` (PR #325): unsent text is recovered, the
  notice says it was deleted on another device, and the newest remaining
  chat or a new one opens.

## Problem

A message posted to a conversation from another client (Mac, iPhone, or
curl) does not appear in the chat already open on the other device until
relaunch. The apps follow only the event stream of runs they started
(`/v1/runs/{id}/events`); the connection watch polls `/v1/version` and
reloads the conversation only on a lost → live transition
(`ChatSessionWatch.swift`). There is no per-conversation change signal.

Acceptance (from the task): post from the Mac with the chat open in the
foreground on the iPhone; the owner bubble, the typing dots, and then the
reply each appear within 3 s, no relaunch. Backgrounded: nothing polls;
on return the chat catches up once. Additions only, on API 3.

## What already exists to build on

- The watch already polls every 2 s while foregrounded
  (`watchPollInterval = .seconds(2)`, 30 requests/min) and pauses in the
  background (`isForegroundActive`). Lost is declared after 2 failures.
- `GET /v1/conversations/{id}` (#221) returns the summary, including
  `last_message_at` and `preview`.
- A reloaded transcript is already enough to show everything: each user
  message carries `run_id` and `run_state` (`queued` / `running` /
  `done` / `error`), and `followQueuedReplies()` already attaches to the
  first queued/running run's SSE stream (with `include_started=true`, so
  the typing state shows even when joining mid-run). The reload-then-
  follow path is exactly what the lost → live transition does today.
- #225's `store/run_wake.py` wakes run SSE readers in-process on claim
  and finish; `accept_chat_message` does not notify anyone yet.

So the missing piece is only a cheap "this conversation changed" signal.
Neither option needs a new way to render messages or stream replies.

## Option A: engine change feed (SSE)

`GET /v1/conversations/{id}/events`: an invalidation stream. Frames carry
no message content, only a change token (below); on a frame the client
reloads messages and calls `followQueuedReplies()`. Keeping frames
content-free avoids a second message format and a resume log: a
reconnect just re-reads the snapshot, so `Last-Event-ID` is unnecessary.

Engine work: generalize `run_wake` to a conversation key (or add a
sibling registry), notify from every writer — `accept_chat_message`
(new), `claim_next_chat_message` and `finish_chat_message` (already
notify the run), `add_message`, conversation patch/delete — plus a
route with the device-revocation watch the run-events route uses, and a
heartbeat frame so proxies/Tailscale do not reap the idle connection
(say every 25 s). Client work: a second SSE task per open chat with
reconnect/backoff, foreground/background lifecycle, and dedupe against
the client's own posts and its own run stream.

Numbers: latency is one RTT after the commit, ~10–100 ms on the tailnet,
so effectively instant. Steady state is 0 requests/min plus ~2.4
heartbeat frames/min on one held connection. Battery: one idle
TCP/TLS connection; the radio wakes on heartbeats and events only. But
the 2 s version poll stays anyway (it is the lost-engine detector; an
SSE drop is ambiguous), so A does not remove the existing wakeups — it
adds a connection on top of them. Failure modes are the long-lived-
connection ones: silent proxy reaping, engine restart, Mac sleep, each
needing reconnect logic that must not miss the change that happened
while disconnected (snapshot-on-connect covers it, if implemented).

## Option B: cheap poll on the existing watch tick

On each watch tick (already every 2 s, foreground only), also fetch a
light change token for the open conversation and compare it with the
baseline. On a change: reload messages once, restore pending bubbles,
`followQueuedReplies()`. That is the lost → live reload, triggered by a
token instead of a transition.

The token must change on every visible transition, which
`last_message_at` alone does not: queued → running (typing dots) and
running → error store no message, and two messages can share a
timestamp. Two ways to build it:

1. Derived, no migration, no writer changes: one indexed query over
   `messages` and `runs` for the conversation — message count, max
   message `rowid`, run count, and counts per run status — hashed or
   concatenated into an opaque string. Status counts change on every
   claim/finish; counts/max change on every insert. Self-healing: a
   writer nobody remembered still moves the token. Cost is a count over
   the conversation's rows per poll; the summary query (#221) already
   does correlated subqueries of this shape, but it also computes
   preview/title, so B should not poll the full summary — add the token
   as a field on `ConversationOut` only if the query stays light, else
   a dedicated `GET /v1/conversations/{id}/change` returning
   `{change_token}` (and 404 for a deleted chat, which the client can
   surface instead of polling a ghost).
2. A `conversations.change_seq` column bumped in the same transaction
   by every writer. Cheapest read (one row), but every current and
   future writer must remember to bump it; a missed writer is a silent
   stale chat, which is the bug we are fixing.

Recommendation inside B: derived token (1). The read is small, the
engine is one owner's Mac, and correctness does not depend on writer
discipline. Revisit if a profile ever shows the count query mattering.

Numbers: +30 requests/min per foregrounded device with a chat open
(60/min total with the version poll), each a small JSON body
(~50–200 bytes) on the already-warm keep-alive connection. Latency is
uniform 0–2 s, mean 1 s, p95 ≈ 1.9 s, plus one RTT and, only on change,
the messages reload. That meets the 3 s acceptance for each step
(bubble, dots, reply) as long as RTT + reload stays under ~1 s, which
holds on a LAN/tailnet; the reload is a full transcript fetch, the one
unbounded term for a very long chat. Battery: the radio already wakes
every 2 s for the version poll, and the token fetch rides the same tick
and connection, so marginal wakeups are zero; the extra cost is one
small request/response per tick. Backgrounded: the watch already sends
nothing; on return, the next tick (≤2 s) catches up once — or
`setForegroundActive(true)` triggers one immediate poll to make it
prompt. Engine restart / Mac sleep / proxy drops need no new handling:
the existing lost → live path already reloads.

Client details B must get right:

- Baseline discipline: record the token that triggered a reload as the
  new baseline before/while reloading, so a change landing during the
  reload differs from the baseline and triggers one more reload instead
  of being swallowed. The client's own post also moves the token; the
  resulting extra reload is harmless (same transcript, pending bubbles
  restored) but can be skipped by refreshing the baseline after a post
  completes.
- Own run streaming: if `transcript.isRunning`, do not reload over the
  stream; mark the chat dirty and reload + `followQueuedReplies()` when
  the stream ends, so a message queued from the other device during
  this device's run is picked up and followed in turn (#150 queue).
- No conversation open (list screen): no token poll. Live list updates
  are out of scope for this task.
- A 404 from the token route means the chat was deleted elsewhere:
  leave it through `leaveDeletedChat` rather than treating it as a
  connection failure.

## Comparison

| | A: SSE feed | B: poll on watch tick |
| --- | --- | --- |
| Latency to bubble/dots/reply | ~RTT (10–100 ms) | 0–2 s, mean 1 s |
| Requests/min, chat open, foreground | 0 (+2.4 heartbeats) | +30 (60 total with version) |
| Battery | idle connection; version poll stays | no new wakeups; rides existing tick |
| Background | connection suspended; snapshot on return | nothing sent; catch-up tick on return |
| New engine surface | route, wake registry, notify in all writers, heartbeat | one token query/route, no writers touched |
| New client surface | SSE task, reconnect/backoff, dedupe | token compare in existing poll, dirty flag |
| Failure modes | reaped/restarted connections, missed-change on reconnect | none new; existing lost → live covers outages |
| Fits #150 queue + start SSE | reload then follow (same as B) | reload then follow (existing code) |

## Recommendation

Option B now. It meets the 3 s acceptance with margin on the owner's
setup, adds no wakeups and no long-lived connection, reuses the reload
and follow machinery that already works, and is a small, testable diff:
one engine token query/route, one client poll branch. Option A's only
win is sub-second latency, which the acceptance does not ask for, and
it does not retire the version poll, so its battery story is not
actually better today.

Revisit A if a later need appears that B cannot serve: live conversation
list, sub-second cross-device feel, or relaxing the 2 s version poll
(which would make an SSE heartbeat the lost-engine detector — a bigger
design than this task).

## Tests

- Engine integration, two clients: client 1 opens/subscribes (polls the
  token), client 2 posts; token changes on accept, again on claim,
  again on finish; a token fetch for a missing conversation is 404;
  token is stable across polls with no writes.
- Client unit: token change triggers one reload and follows the queued
  run; unchanged token reloads nothing; change during own run defers to
  stream end; background sends no polls, foreground catches up once.
- Scripted Simulator/Mac check, run by the lead before merging: post
  from Mac (or curl) with the iPhone chat foregrounded; bubble, dots,
  reply each within 3 s; repeat backgrounded → foreground.
