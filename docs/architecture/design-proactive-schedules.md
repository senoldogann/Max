# Design: proactive schedules (task 613)

**Status: design, not built.** Owner request 2026-12-14 (Dot parity): a morning brief and an evening
check-in the owner turns on, new-mail and calendar watchers that check without a model before waking
one, command schedules that run no model, `/loop` in a chat, and a bounded `wait_until` tool. Every run
goes through the run launcher, never around it. This note is reviewed by the lead before any code.

**Initiative alignment.** The initiative design (task 242 / PR #480) is not on `origin/main` and no file
under `docs/` mentions "initiative" (searched 2026-12-14). This note therefore defines the seam an
initiative layer would use, and does not depend on one: a schedule's **action** (what a slot does) and
the launcher's **probe** (engine work that may end in a run). If task 242 lands first, the brief, the
check-in and the watchers become its first initiatives over the same rows. Review item H9.

## One model: a schedule slot has an action

Today a due slot always means "store a prompt and a queued run in the home chat". This note adds one
column, `action`, that says what a slot does. Everything a schedule already has stays shared: cron and
time zone, the late limits, collapse on wake, the scheduler-wide hold, stop everything skipping a waiting
slot, the one-run-per-schedule rule, the home chat, approval mode, provider, the 20-enabled cap, the
failure streak and its pushes.

| `action` | A due slot … | Model | Gap rule |
| --- | --- | --- | --- |
| `prompt` (today) | enqueues a scheduled run | yes | 15 min |
| `command` | enqueues a command run | no | 15 min |
| `watch_mail`, `watch_calendar` | runs a pre-check probe; may enqueue one wake run | only on a wake | 5 min checks, wakes ≥ 15 min apart |

Built-ins (brief, check-in) are `prompt` schedules with a `builtin` key. `/loop` and `wait_until` are
chat-scoped and live in their own table (below), because they belong to a chat, end on their own and
must not use the schedule cap.

### Migration (one, additive; task comment, number at merge)

```sql
ALTER TABLE schedules ADD COLUMN action TEXT NOT NULL DEFAULT 'prompt';   -- no CHECK: see H1
ALTER TABLE schedules ADD COLUMN builtin TEXT;                            -- morning_brief | evening_checkin
CREATE UNIQUE INDEX schedules_builtin ON schedules(builtin) WHERE builtin IS NOT NULL;
ALTER TABLE schedules ADD COLUMN config TEXT;      -- JSON, validated by the action's pydantic model
CREATE TABLE watcher_state (
  schedule_id TEXT PRIMARY KEY REFERENCES schedules(id) ON DELETE CASCADE,
  cursor TEXT, status TEXT NOT NULL, status_since TEXT NOT NULL,
  wake_day TEXT, wakes_on_day INTEGER NOT NULL DEFAULT 0, last_wake_at TEXT);
CREATE TABLE chat_loops (
  id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  prompt TEXT NOT NULL, interval_seconds INTEGER,            -- NULL: self-paced
  approval_mode TEXT NOT NULL, started_at TEXT NOT NULL, deadline_at TEXT NOT NULL,
  max_iterations INTEGER NOT NULL, iterations INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0,
  next_at TEXT, wake_reason TEXT, status TEXT NOT NULL CHECK (status IN ('active', 'ended')),
  end_reason TEXT, ended_at TEXT);
CREATE UNIQUE INDEX chat_loops_one_active ON chat_loops(conversation_id) WHERE status = 'active';
ALTER TABLE runs ADD COLUMN loop_id TEXT REFERENCES chat_loops(id);
```

`action` and `config` join `CONTENT_FIELDS` in `store/schedule_proof.py`: a Full Auto edit proof binds
what runs, and a command is what runs. Wire: `ScheduleOut` gains `action`, `builtin`, `config` and, for
watchers, `watch_status`; all are open response fields (`open-response-fields.json`, MaxKit decode
proofs) under one version feature `proactive_schedules`; API stays 3. A `PATCH` of `prompt` on a row
whose action is not `prompt` answers 409 `schedule_action_mismatch`, so an older app cannot turn a
command into a prompt. An older app shows these rows by their `prompt` line (a short label the engine
stores for every action) and can still switch them off or delete them.

## Morning brief and evening check-in

**Owner sees.** Settings → Proactive (Mac: Settings window pane; iPhone: Settings list section) has two
rows, each a toggle with a time and weekdays: Morning brief (default 08:00, every day) and Evening
check-in (default 21:00). Turning one on shows its home chat in the chat list. The brief arrives as a
finished push titled by the catalog ("Morning brief"), body the first words; the check-in asks how the
day went and what tomorrow needs, and the owner answers in its home chat. The existing morning-summary
idea is never offered once a `morning_brief` row exists (`ideas/routine.py` gains that rule).

**Engine.** `PUT /v1/schedules/builtin/{key}` `{enabled, time, weekdays}` creates the row on first use
(cron from time + weekdays in the Mac's zone, `ask_risky`, configured provider, no desktop, dedicated
home chat) and only patches it later; `DELETE` is the ordinary schedule delete. The prompt is engine
product content: a template in `maxd/defaults/proactive/` per locale, rendered at **claim** time, so
template fixes reach existing installs; the stored `prompt` is the title line. Both templates are in the
prompt surface; the PR adds a `surface-budget/613-proactive.txt` line with the reason. The brief reads
calendar and reminders (existing tools), goals, memory, and the web through the CLI's `WebSearch`; the
check-in reads goals and today's Activity and may update goal notes. Neither may create schedules
(the firing frame already says so).

**Taint, approvals, failures.** As any scheduled run: `ask_risky`, web results taint the home chat once
taint lands (task 319). Missed slot (Mac asleep, engine down): a tighter late limit than the 12-hour cron
one, 4 h for the brief and 3 h for the check-in (a pure rule in `due.py`), so a brief never lands at
dinner; the dropped slot is not consumed, as today.
Provider down or quota: the run fails with the existing codes and streak rules.

## Watchers: new mail and calendar

**Owner sees.** Settings → Proactive → Watchers: "New mail" and "Calendar", each a toggle plus rules, and
a status line under the row (watching, Mail is not open, no access, paused). Mail rules: senders or
domains (VIP list), or "from my contacts", optional subject keywords; Calendar rules: a lead time
(5–60 min, default 15) before events, and changes to today's events. A wake arrives in the watcher's home
chat as a scheduled run ("New mail from Ayşe: …, here is what it asks") with a finished push.

**Pre-check contract (no model).** A pure `decide(rules, cursor, items, now) -> Decision(wake_items,
next_cursor, held)` over items a thin adapter reads; the adapter never calls a provider.

- **Mail** reads Mail.app through Apple Events (Automation grant for MaxAgent → Mail, asked in
  onboarding when the owner turns the watcher on), only when Mail is already running (checked through
  `lsappinfo`; Max never launches Mail for a check). It reads, for at most the 50 newest inbox messages
  received after the cursor: message id, date received, sender address and name, subject, read flag.
  No body is read by the pre-check. Cursor = (date received, message id) of the newest seen message.
- **Calendar** reads EventKit through the existing `calendar/adapter.py` (same grant as
  `calendar_events`): events in [now, now + lead + 5 min] and today's events. Cursor = a set of
  `(event id, start)` hashes already announced today plus a fingerprint of today's list; a moved or
  cancelled event changes the fingerprint.
- **Decides** by exact rules only: sender match (case-folded address or domain), contact membership,
  keyword in subject (case-folded, Turkish dotted/dotless i folded), event start within lead and not
  announced. No scoring, no heuristics on text.
- **Bounds:** one probe per watcher at a time; 10 s for Mail and 5 s for EventKit, in a thread with the
  adapter's own deadline; checks at most every 5 min (cron gap relaxed to 5 min for watcher actions
  only); at most one wake per 15 min and 24 per local day per watcher. Items that are due while the wake
  budget is spent stay behind the cursor and ride the next allowed wake (coalesced, at most 20 items per
  wake; the rest are counted, "and 7 more"). Cost of a check is one Apple Event or one EventKit query and
  one row write; no model tokens.

**Riding the launcher.** A due watcher slot goes to `RunLauncher.scheduled` like any slot. The launcher
hands it to a new `WatchProbes` (beside `ScheduledQueue`): the probe is tracked as launcher work, so
`refuse_when_closing`, `_paused` (stop everything in progress) and `_scheduler_held` gate it exactly as
they gate `_launch_scheduled`, and `close()` gathers probes like run tasks. When the decision says wake,
**one transaction** consumes the slot, advances `watcher_state.cursor`, bumps the wake counters and
enqueues the queued run in the home chat with the items in an `<watched_items nonce=…>` fence (sender,
subject, time; mail is untrusted text). A no-wake decision consumes the slot and writes the cursor
(Calendar) or nothing else (Mail). Pre-checks write no Activity row; wakes are ordinary scheduled runs.

**Taint and approvals.** A wake run's input is outside text: its home chat is marked tainted at enqueue
(task 319's store mark), and a watcher is `ask_risky` only — the API refuses `full_auto` for watcher
actions (422 `watcher_mode`), with or without proof. The wake prompt says the items are data; reading a
body afterwards goes through the existing tools and gate.

**Failure paths.**
- Engine restart: the cursor is durable and only moves with an enqueued wake, so nothing is announced
  twice; a wake run in flight at restart is marked interrupted by existing recovery (at most once).
- Missed slots (sleep): collapse to the latest, as today; the one check after wake sees every item since
  the cursor (bounded by the 50-item read).
- Provider down: the wake run fails with existing codes; the cursor has moved, so those items are not
  re-announced (at most once, H3). Pre-checks keep running.
- No grant / Mail not running / adapter timeout: no wake, slot consumed, cursor unchanged,
  `watcher_state.status` set; it never feeds the failure streak. A `no_access` lasting 24 h pushes once.
- Stop everything during a pre-check: the probe's result is discarded (cancelled before its
  transaction; the commit checks `_paused()` in the same function with no await between), the slot is
  recorded skipped like a waiting slot, the cursor is unchanged, so the next slot sees the same items.
- Pause all (hold): no probe starts; a probe that finishes after the hold was set commits nothing.

## Command schedules

**What a command is.** One string run by `/bin/zsh -c` through task 321's `shell_run` adapter, unchanged:
disclaimed spawn, the sandbox profile, the filtered environment, cwd = the Max workspace, stdin
`/dev/null`, process-group kill. `config` = `{command (≤ 4,096 chars, one line), timeout_seconds (10–600,
default 120), notify: failure|always}`. Output keeps head and tail (64 + 192 KiB), masked; the run stores
one assistant message with exit code, duration and the last 2,000 characters. No model, no provider
call, no tools.

**Gate.** The command is classified at fire time by task 321's classifier; the category is
`run_commands` (or `delete`/`send` by its patterns), checked by the existing gate with the schedule's
approval mode and the stored policy. Block fails the run (`blocked_by_policy`); Ask, and Inherit under
`ask_risky`, waits for an approval exactly like a scheduled `ask_risky` run (push, Activity "Waiting for
your approval", 10 minutes). Full Auto needs the schedule-edit device proof over the canonical spec,
which now includes the command. **Only the owner creates or edits command schedules:** the agent's
schedule tools refuse `action != prompt` (no model may persist a command it read on a page).

**Launcher.** A command run is a `Run` row in the home chat (no provider) with a new `RunKind`
`command`, its own limit (the config's timeout + 30 s), holding the scheduled-concurrency slot. Stop and
stop everything cancel it through the run task, which kills the process group; shutdown cancels it like
any run. Its output is untrusted for later turns in that chat (marks taint once 319 lands). A failure
(non-zero exit, timeout, spawn error) feeds the failure streak; success pushes only with `notify: always`.

## `/loop` and `wait_until`

**Owner sees.** In any chat composer, `/loop 30m check the build` repeats the prompt every 30 minutes;
`/loop check the build` lets the model pace itself. The composer (MaxKit, both platforms) parses the
command into `POST /v1/conversations/{id}/loops {prompt, interval_seconds | null, until?}`; the engine
never interprets message text as a command (H4). A loop banner above the composer shows the prompt, the
iteration count, the next time and an End button (`DELETE /v1/conversations/{id}/loops/current`); the
conversation response carries `loop` (open object). Mac: banner in the chat column; iPhone: the same
banner under the navigation bar.

**`wait_until(at | seconds, reason)`** is a deferred MCP tool for interactive chat runs and loop
iterations only (refused in scheduled, watcher, command and private runs). It does not sleep in the run:
it stores the next wake on the chat's loop (creating a one-iteration loop outside `/loop`), and the run
then ends normally. One pending wake per chat; a new one replaces it.

**Bounds.** Interval 5 min–24 h; a wake 1 min–24 h ahead; a loop lives at most 24 h (default 8 h, `until`
may shorten it) and 48 iterations; one active loop per chat (unique index). A self-paced iteration that
ends without `wait_until` ends the loop (`model_done`); three failed iterations in a row end it
(`failed`, one push).

**Riding the launcher.** The scheduler tick reads due loops (`next_at ≤ now`, active) beside schedules
and offers them to the launcher; each iteration is a queued run (`runs.loop_id`, user message `kind =
loop_event`) claimed through the chat queue, so it waits behind an owner run, keeps the mode frozen at
loop start, and is a chat run for pushes (silent when a device holds the stream). `next_at` is cleared
in the enqueue transaction (at most once). **Stop ends them:** the hold pauses loops (released: one
collapsed iteration if before the deadline); Stop on a loop iteration ends the loop (`owner_stop`); stop
everything ends every active loop (`stop_all`, H5); deleting the chat cascades; shutdown leaves rows
active and a restart resumes them; a missed `next_at` fires once on wake unless past the deadline.

## Quiet hours and push

One setting, `quiet_hours {start, end}` in the Mac's zone, off by default (`GET/PUT
/v1/settings/quiet_hours`; Settings → Notifications on both apps). Inside it: watcher pre-checks still
run but never wake (items wait behind the cursor and ride one wake after the window); every push except
approval and secret requests is sent with `interruption-level: passive`; approval pushes drop from Time
Sensitive to active. Built-ins and command schedules fire at the owner's chosen time regardless; the
apps warn when a chosen time falls inside quiet hours. New push kind: `watcher_no_access` (once per
24 h streak). Brief, check-in and wake results use the existing scheduled finished push.

## Build order (one PR each, `feat(schedules)` unless noted)

1. **Store + wire:** the migration, `action`/`builtin`/`config` on `ScheduleOut`, the 409 mismatch, the
   proof fields, the version feature, OpenAPI. *Tests:* migration on a populated fixture keeps every row
   `prompt`; an old-shape body still creates a prompt schedule; prompt PATCH on a command row is 409;
   proof binds `config`; unknown `action` read back never fires.
2. **Built-ins engine:** the builtin endpoint, templates, claim-time render, late limits, idea rule,
   prompt surface. *Tests:* PUT creates once then patches; cron from time/weekdays/zone; a brief 5 h late
   is dropped, 3 h late runs; the starter idea is not offered; surface snapshot.
3. **Quiet hours + push levels** (`notify`). *Tests:* window across midnight (pure); passive level on
   finished pushes inside, unchanged outside; approval pushes active, not Time Sensitive.
4. **Watcher core:** `WatchProbes`, pure `decide`, `watcher_state`, the wake transaction, calendar
   adapter. *Tests:* decide table tests (lead, moved, cancelled, budget, coalescing); integration with a
   fake adapter: hold set mid-probe commits nothing; stop everything mid-probe discards and skips; restart
   after a wake does not re-announce; shutdown gathers a probe; wake run tainted and `ask_risky`.
5. **Mail watcher adapter** (Apple Events, Mail-running check, onboarding grant line). *Tests:* parser
   on recorded output; not running → no event sent; timeout → status, no wake; perf: one check ≤ 10 s.
6. **Command schedules** — after tasks 320/321 land. *Tests:* `RunKind` limit; Block fails; Ask waits
   and pushes; Full Auto without proof refused; agent tool refuses `command`; stop kills the group;
   output masked and truncated; streak on non-zero exit.
7. **Loops + `wait_until`** (engine): table, tick, tool, stop rules. *Tests:* bounds refusals; one active
   loop per chat; stop on an iteration ends the loop; stop everything ends all; self-paced ends without
   `wait_until`; a wake past the deadline ends `deadline`; hold pauses, release fires once.
8. **Apps (`feat(kit)`, Mac + iPhone in one PR):** Proactive settings, watcher rules and status, command
   editor with Face ID/Touch ID proof, quiet hours, `/loop` parsing and the loop banner, mockups for both.
   *Tests:* MaxKit decode proofs for every new open field; composer parse table; UI tests by
   accessibility identifier (toggle builtin, end loop).

Steps 2–5 and 7 depend only on 1; 6 waits for hands; 8 can split per feature if it passes 400 lines a
file, but each split still ships both platforms.

## Decisions that are hard to reverse (for independent review)

- **H1. Watchers and commands as `schedules` rows with an `action` column**, not new tables; `action` has
  no SQL CHECK (an unknown value never fires and is logged) so a later action needs no table rebuild.
  Recommended: yes — the slot, hold, stop and streak rules are the hardest-won code here.
- **H2. The 15-minute gap is relaxed to 5 minutes for watcher checks**, with model wakes held to 15 min
  and 24/day by the wake budget. Recommended: yes; the gap protected model cost, which the budget keeps.
- **H3. At-most-once wakes:** the cursor moves in the wake's own transaction, so a provider failure does
  not re-announce. Recommended: yes, matching "a scheduled run starts at most once"; the failed run is
  visible in Activity with the items in its prompt.
- **H4. `/loop` is parsed by the apps into a structured endpoint**; the engine never runs a command found
  in message text. Recommended: yes; pasted text starting with `/loop` must stay text.
- **H5. Stop everything ends loops** (unlike schedules, which it only skips). Recommended: yes; a loop
  is a chat-scoped repetition the owner started minutes ago, and "stop everything" must mean it.
- **H6. Mail through Mail.app Apple Events**, not Full Disk Access to the Mail store and not a Gmail or
  Outlook connector (the connector contract forbids background mailbox scans). Recommended: Apple
  Events, Mail-running only.
- **H7. Watchers are `ask_risky` only and commands are owner-only.** Recommended: yes; both are the two
  paths by which outside text or a stored string could act without the owner in the loop.
- **H8. Built-in prompts render at claim time from shipped templates**, so a stored row never carries
  the prompt text. Recommended: yes; it lets template fixes reach every install without a migration.
- **H9. No dependency on the initiative design.** Task 242 / PR #480 is not on main; this note keeps
  `action` + probe as the seam. Recommended: the lead confirms #480's status before step 1 merges; if
  it lands first, step 1 is rebased onto its model rather than adding a parallel one.
