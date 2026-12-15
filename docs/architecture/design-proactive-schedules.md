# Design: proactive schedules (task 613)

**Status: design, revised after red-team review r1 (ACCEPT WITH CHANGES), not built.** Owner request
2026-12-14 (Dot parity): a morning brief and an evening check-in the owner turns on, new-mail and calendar
watchers that check without a model before waking one, command schedules that run no model, `/loop` in a
chat, and a bounded `wait_until` tool inside it. Every run goes through the run launcher, never around it.

## Ownership

613 owns **work the owner sets to a time or an event**. It does not own model-discovered preparation or
push behaviour. #480 (task 242, `initiative.md`) refuses schedule rows for initiatives, so the two
designs complement each other and neither builds on the other's rows.

| Concept | Owner | Rule |
| --- | --- | --- |
| Owner-set, clock-triggered runs (brief, check-in, command schedules) | 613 / `schedules.md` | Schedule rows, home chat, cap, streak, Feed. #480 excludes morning/evening sweeps. |
| Owner-set, event-triggered runs (mail and calendar watchers) | 613 | The owner sets the rules; a probe checks them through the launcher. Nothing is model-discovered. |
| Model-discovered preparation from dated owner statements | #480 / task 242 | No schedule rows, no home chat, `run_kind = initiative`, its own tables and quota. 613 claims none of it. |
| Chat-scoped repetition (`/loop`, `wait_until`) | 613 | An owner chat feature, not an initiative. |
| Storage run discriminator `runs.run_kind` | Task 404 (shared with 242) | 613 command and loop runs have a conversation, so they are `conversation` in storage. `command` is only a watchdog `RunKind` in `api/run_limits.py`. |
| Quiet hours, push interruption levels, lock-screen text, delivery budget | **Task 211** | 613 builds none of it. One `quiet_hours` setting from 211 is read by watchers and by #480. Until it lands, 613 pushes with today's levels. |
| Device proof for more unsolicited behaviour | `device-proof.md` | `watcher_enable` (613) and `initiative_enable` (#480) follow one rule: turning on unsolicited reading or delivery needs proof, turning it off never does. |
| Stop everything | `agent/runs.md` | One written rule: it ends loops, cancels initiative plans and skips waiting schedule slots. |
| Settings surface | `mac-design.md` / apps | One "Proactive" pane on the Mac and one section on the iPhone: builtins, watchers and, later, #480's "Prepare for upcoming plans" switch. General links to it. |
| Naming | 613: version feature `proactive_schedules`; 242: `initiative` | Neither uses the other's name. |

## One model: a schedule slot has an action

A new `action` column says what a due slot does. Every action shares a schedule's existing behaviour:
cron and zone, late limits, collapse on wake, the hold, stop everything skipping a waiting slot, one run
per schedule, home chat, approval mode, provider, the failure streak and the 20-enabled cap (watchers
count toward it, and the apps say so).

| `action` | A due slot … | Model | Pace |
| --- | --- | --- | --- |
| `prompt` (today) | enqueues a scheduled run | yes | owner cron, 15-minute floor |
| `command` | enqueues a command run | no | owner cron, 15-minute floor |
| `watch_mail`, `watch_calendar` | runs a probe; may enqueue one wake run | only on a wake | engine-fixed 5 min; wakes ≥ 15 min apart |

Built-ins (brief, check-in) are `prompt` rows with a `builtin` key. `/loop` has its own table: it belongs
to a chat, ends on its own and does not count toward the cap.

**`action` rules (H1).** `action` is set at create and never changes: a PATCH carrying it is 409
`schedule_action_immutable`. Storage keeps an open string with no CHECK on `action` (a new value would
otherwise rebuild a table `runs.schedule_id` references), so every reader treats an unknown action as
inert and logs it: the due tick, the morning-summary idea matcher, the Feed, `schedule_list`, the cap
and the proof each get a test that an unknown action never fires and is never offered. `config` is
validated against the action's pydantic model on every write; a row that fails on read is inert too.
`schedule_list` (agent tool) returns prompt rows in full and any other row as one redacted line (label,
action, enabled): no command string or watcher rule reaches the model. No agent tool creates, enables,
edits or deletes a row with `action != prompt`, including any future `update_schedule`.

### Step 1 migration (additive; task comment, number at merge)

```sql
ALTER TABLE schedules ADD COLUMN action TEXT NOT NULL DEFAULT 'prompt';  -- open: see H1
ALTER TABLE schedules ADD COLUMN builtin TEXT
  CHECK (builtin IS NULL OR action = 'prompt');                          -- fixed, never grows
ALTER TABLE schedules ADD COLUMN config TEXT;  -- JSON, validated by the action's model; never queried
CREATE UNIQUE INDEX schedules_builtin ON schedules(builtin) WHERE builtin IS NOT NULL;
```

Step 1 creates nothing else: `watcher_state` ships with step 4, `chat_loops` and `runs.loop_id` with
step 7 (after 404's `runs` rebuild, or in its column copy; the lead orders it once). A non-prompt row's
label is stored in `prompt`, never empty, because older apps need it to decode a `Schedule`.

**Proof bytes.** For `action = prompt` rows the canonical spec in `store/schedule_proof.py` stays
exactly v1: the six fields MaxKit's `scheduleEditCanonicalSpec` signs today (`approval_mode, cron, kind,
prompt, run_at, timezone`). Every other action uses a v2 spec that adds `action` and `config` (sorted
keys, same escaping). Test vectors for both are pinned in the engine and in MaxKit. An older app that
edits a command row signs v1 where the engine expects v2, and the edit is refused (fail closed).

**Wire.** `ScheduleOut` gains `action`, `builtin`, `config` and `watch_status`, all open response fields
under the version feature `proactive_schedules`; the API stays 3. New apps send `action`/`config` only
when `/v1/version` lists the feature. Older apps can still toggle `enabled` and delete; MaxKit's error
decoding falls back to a generic message for an unknown `code` (tested). New codes: 409
`schedule_action_immutable`, `schedule_action_mismatch` (prompt PATCH on a non-prompt row),
`schedule_builtin_prompt`, `watcher_pace_fixed`; 422 `watcher_mode`, `builtin_mode`,
`watcher_rules_too_broad`, `command_needs_ask`.

## Morning brief and evening check-in

**Owner sees.** Settings → Proactive has two rows, each a toggle with a time and weekdays: Morning brief
(default 08:00, every day) and Evening check-in (default 21:00). Turning one on shows its home chat in
the chat list. The brief arrives as a finished push titled by the catalog. The check-in asks how the day
went and what tomorrow needs, and the owner answers in its home chat. Once a `morning_brief` row exists,
the morning-summary idea is never offered (`ideas/routine.py`).

**Engine.** `PUT /v1/schedules/builtin/{key}` `{enabled, time, weekdays}` creates the row on first use
(cron from the time and weekdays in the Mac's zone, `ask_risky`, the configured provider, no desktop,
its own home chat) and patches it afterwards. `DELETE` is the ordinary schedule delete. The prompt is
product content: one template per locale in `maxd/defaults/proactive/`, rendered at **claim** time so
fixes reach existing installs. The stored `prompt` is only the title line. Both templates are in the
prompt surface, plus a `surface-budget/613-proactive.txt` line with the reason. The brief reads calendar,
reminders, goals, memory and the web (the CLI's `WebSearch`). The check-in reads goals and today's
Activity and may update goal notes. Neither may create schedules.

**Built-in rules (H8).** A `prompt` PATCH on a row with `builtin` set is 409 `schedule_builtin_prompt`:
an older app's editor sends `prompt` when the owner retypes it (`ScheduleDraft.patch`), and the engine
refuses rather than store a title it would ignore (tested with that old-shape PATCH). Built-ins are
Ask-only: `full_auto` is 422 `builtin_mode` with or without proof, since a proof would sign a title while
the text that runs changes with each engine update. Each run records the template id and version
(`runs.prompt_version`). `config` reserves `{"extra": "…"}` (≤ 280 characters, owner-only, fenced as owner
text) for a later owner addition, so it needs no second migration.

**Taint, late slots, failures.** Until task 319's taint mark lands, brief runs use a reduced tool set:
no memory write, no schedule create, no browser, no hands. After it lands, web results taint the home
chat as usual. Late limits are a pure rule in `due.py` keyed on `builtin`, not on the cron shape: 4 h for
the brief and 3 h for the check-in, so a brief never lands at dinner. A dropped slot is not consumed.
Provider failures use the existing codes and streak.

## Watchers: new mail and calendar

**Owner sees.** Settings → Proactive → Watchers has "New mail" and "Calendar". Each has a toggle, its
rules and a status line (watching, Mail is not open, no access, degraded, paused). Mail rules: senders or
domains (VIP list), "from my contacts", optional subject keywords. Calendar rules: a lead time (5–60 min,
default 15) before events, and changes to today's events. A wake arrives in the watcher's home chat as a
scheduled run.

**Enabling (H7).** Turning on a mail watcher, or changing its rules, needs device proof: purpose
`watcher_enable`, target `schedule:{id}:<sha256 of the canonical rules>`; turning it off needs none.
Catch-all rules (an empty sender list with no keywords, or more than 50 domains) are 422
`watcher_rules_too_broad`; otherwise a stolen device bearer could route every subject into a chat it can
read with no approval. The calendar watcher needs no proof: a bearer-driven run can already read
`calendar_events`. Watchers are Ask-only (`full_auto` is 422 `watcher_mode`).

**Pace (H2).** The engine owns it: `WATCH_CHECK_SECONDS = 300`, the engine writes the cron `*/5 * * * *`,
and a PATCH of `cron`, `kind` or `run_at` on a watcher is 409 `watcher_pace_fixed`. The 15-minute
validator stays unconditional; watchers bypass it in one place in the store, keyed on the **stored**
action. Probes hold no scheduled-concurrency slot; all watcher wakes share **one** of the two scheduled
slots (`SCHEDULED_RUN_CONCURRENCY = 2`), so they never starve the owner's schedules. Each watcher wakes at
most once per 15 min and 24 times per local day.

**Probe contract (no model).** A pure `decide(rules, state, items, now) -> Decision(wake_items,
next_cursor, pending)` runs over items that a thin adapter reads. The adapter never calls a provider.
- **Mail** reuses PR #522's adapter (task 612, `feat/task-612-apple-mail`): `maxd/mail/scripts.py` stays
  the one module holding Mail scripts and `maxd/mail/runner.py` the one place they run (JXA on stdin
  through `osascript`, inputs as one JSON literal). Step 5 adds one fixed `watch_script` and
  `AppleMail.watch(since, limit)`; no model-supplied parameter reaches it.
  - Max never launches or relaunches Mail: the adapter takes Mail's PID (`NSRunningApplication` /
    `lsappinfo`) and addresses that process, never the bundle id, so a Mail that quit in between is not
    relaunched; the script also returns `{running: false}` first, like 612's reply sweep. Step 5 starts
    by proving PID targeting from JXA on macOS 26; if it fails, the step goes back to the lead.
  - A lint test fails when a module outside `maxd/mail/` targets `com.apple.mail` or `Application('Mail')`;
    task 321 spawns are disclaimed (tested), so shell commands never inherit the Automation grant.
  - It reads at most 50 inbox messages after the cursor, oldest first: message id, date received,
    sender address and name, subject, read flag. No body.
  - "From my contacts" needs the **Contacts** grant: onboarding names it, and the rule is off while denied.
- **Calendar** reads EventKit through the existing `calendar/adapter.py`, with the same grant as
  `calendar_events`. It reads events in [now, now + lead + 5 min] and today's events. Its cursor is the
  hashes of `(event id, start)` pairs announced today plus a fingerprint of today's list.
- **Decides** by exact rules only: sender match (case-folded address or domain), contact membership,
  keyword in subject (case-folded, with Turkish dotted and dotless i folded) and an event start within the
  lead that has not been announced. A sender match never raises trust: From is spoofable, and the items
  stay untrusted data.
- **Cursor (bug fix).** Every check advances the mail cursor `(date received, message id)` past
  everything it read, matched or not, so the same set is never re-read and older matches are not skipped
  later. Matches held while the wake budget is spent go to `watcher_state.pending` (ids plus header
  fields, at most 20, overflow counted). The wake transaction drains `pending` first, and the wake says
  "and 7 more" for the overflow.
- **Bounds:** one probe per watcher at a time, with a 10 s deadline for Mail and 5 s for EventKit, in a
  thread. A check costs one Apple Event or one EventKit query plus one row write, and no model tokens.

```sql
-- step 4 (task comment, number at merge)
CREATE TABLE watcher_state (
  schedule_id TEXT PRIMARY KEY REFERENCES schedules(id) ON DELETE CASCADE,
  cursor TEXT, pending TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL, status_since TEXT NOT NULL,
  wake_day TEXT, wakes_on_day INTEGER NOT NULL DEFAULT 0, last_wake_at TEXT,
  wake_failures INTEGER NOT NULL DEFAULT 0);
```

**Riding the launcher.** A due watcher slot goes to `RunLauncher.scheduled` like any slot, which hands it
to a new `WatchProbes` (beside `ScheduledQueue`). Probes count as launcher work, so `refuse_when_closing`,
`_paused` and `_scheduler_held` gate them exactly as they gate `_launch_scheduled`, and `close()`
gathers them. Every decision commits in **one transaction**: it consumes the slot, writes the cursor and `pending`,
and on a wake bumps the counters and enqueues the run with the items in a `<watched_items nonce=…>`
fence. Probes write no Activity row; wakes are ordinary scheduled runs. 612's reply sweep loop is not
reused; only the adapter is shared.

**Taint.** Task 319's store taint mark is a **hard dependency** of step 4: the home chat is marked tainted
at wake enqueue, the prompt says the items are data, and reading a body goes through the existing gate.

**Failure paths.** Restart: cursor and `pending` are durable, so nothing is announced twice; a wake in
flight is marked interrupted by existing recovery (at most once, H3). Sleep: missed slots collapse, and
checks read forward from the cursor 50 at a time. Provider down: the wake fails with the items in its
user turn; wake failures **never** feed the schedule failure streak, so an outage never switches a
watcher off; `wake_failures` counts them in a row, and after 3 the status is `degraded` with one push
(reset by the next good wake). No grant, Mail closed or timeout: no wake, slot consumed, cursor
unchanged, status set, no streak; `no_access` for 24 h pushes once. Stop everything or a hold during a
probe: the result is discarded (`_paused()`/held checked in the committing function with no await in
between) and the slot is recorded skipped.

**Pushes (H3).** A wake's finished or failed push carries fixed catalog text only ("New mail from a
VIP", "Calendar: event soon") plus the chat deep link. It never carries a subject, a sender or the
reply's first words, because those come from attacker-controlled mail and would show on the lock
screen. Interruption level and quiet hours come from task 211.

**Contract amendments (step 5 PR).** `docs/connectors.md` gains one explicit exception to "no background
mailbox scan": the local Mail watcher, turned on by the owner with device proof, reads only the listed
header fields and stores only a cursor and at most 20 pending headers, never bodies, and nothing in
memory, ideas or backups. `docs/permissions.md` names the Mail Automation and Contacts grants and what
each allows.

## Command schedules

**What a command is.** One string run by `/bin/zsh -c` through task 321's `shell_run` adapter, unchanged:
disclaimed spawn, the sandbox profile, the filtered environment, cwd = the Max workspace, stdin
`/dev/null`, process-group kill. `config` = `{command (≤ 4,096 chars, one line), timeout_seconds (10–600,
default 120), notify: failure|always}`. Output keeps the head and tail (64 + 192 KiB), masked. The run
stores one assistant message with the exit code, duration and the last 2,000 characters. No model, no
provider, no tools.

**Gate.** Task 321's classifier classifies the command at fire time; the existing gate checks it with
the schedule's approval mode and the stored policy. Block fails the run (`blocked_by_policy`); Ask waits
for an approval exactly like a scheduled `ask_risky` run. Only the owner creates or edits commands.

**Full Auto may not run a file the agent can write (H7).** Otherwise an injected page could rewrite
`./backup.sh` under an approved command. Full Auto needs the schedule-edit proof over the v2 spec, and
the command is pinned: argv[0] is an absolute path outside the Max workspace and every folder task 322's
file hands can write, and every script file the command names (argv[0] and any argument that resolves
to a file) is hashed at save into `config.pins`, covered by the proof; at fire a mismatch fails the slot
with `command_changed` (a pure check at save and fire). A command that cannot be pinned (relative or
workspace paths, an interpreter reading stdin) is 422 `command_needs_ask` and runs only under Ask.

**Launcher.** A command run is a `Run` row in the home chat (no provider) with the new watchdog
`RunKind` `command`. Its limit is the configured timeout plus 30 s, and it holds a scheduled-concurrency
slot. Stop, stop everything and shutdown cancel it through the run task, which kills the process group.
Its output is untrusted for later turns (taint). A non-zero exit, a timeout or a spawn error feeds the
failure streak. Success pushes only with `notify: always`.

## `/loop` and `wait_until`

**Owner sees.** In any chat composer, `/loop 30m check the build` repeats the prompt every 30 minutes,
and `/loop check the build` lets the model pace itself. The composer (MaxKit, both platforms) parses it
into `POST /v1/conversations/{id}/loops {prompt, interval_seconds | null, until?}` only when `/v1/version`
lists `proactive_schedules` (H4); otherwise the text is sent as-is. The engine never reads a command out
of message text. A banner shows the prompt, iteration count, next time, chat mode and End
(`DELETE …/loops/current`): in the chat column on the Mac, under the navigation bar on iPhone.

**`wait_until(at | seconds, reason)`** is served only in an iteration of an owner-started loop. Every
other run is refused. The tool does not sleep: it stores the loop's next wake, and the run ends normally.
It is also refused in a tainted chat once 319 lands. A model can never start a run of its own outside a
loop the owner started.

**Bounds.** Interval 5 min–24 h; a wake 1 min–24 h ahead; a loop lives at most 24 h (default 8 h, `until`
may shorten it) and 48 iterations; one active loop per chat (unique index). A self-paced iteration that
ends without `wait_until` ends the loop (`model_done`); three failures in a row end it (`failed`, one
push). The mode is frozen at loop start, and a Full Auto loop drops to Ask when the chat becomes tainted.

**Riding the launcher.** The tick reads due loops beside schedules; each iteration is a queued run
(`runs.loop_id`, user message `kind = loop_event`) claimed through the chat queue, behind any owner run.
`next_at` is cleared in the enqueue transaction (at most once). Step 7 adds the table:

```sql
CREATE TABLE chat_loops (
  id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  prompt TEXT NOT NULL, interval_seconds INTEGER, approval_mode TEXT NOT NULL, started_at TEXT NOT NULL,
  deadline_at TEXT NOT NULL, max_iterations INTEGER NOT NULL, iterations INTEGER NOT NULL DEFAULT 0,
  failures INTEGER NOT NULL DEFAULT 0, next_at TEXT, wake_reason TEXT,
  status TEXT NOT NULL CHECK (status IN ('active', 'ended')), end_reason TEXT, ended_at TEXT);
CREATE UNIQUE INDEX chat_loops_one_active ON chat_loops(conversation_id) WHERE status = 'active';
ALTER TABLE runs ADD COLUMN loop_id TEXT REFERENCES chat_loops(id);  -- ordered against task 404
```

**Stop rules (H5).** A **hold pauses** loops (on release, one collapsed iteration if before the
deadline). **Stop everything ends** every active loop (`stop_all`) and any pending `wait_until` wake.
Stop on an iteration ends that loop (`owner_stop`); deleting the chat cascades; shutdown leaves loops
active and a restart resumes them. The banner's help text says why: a hold is temporary, stop everything
means stop.

## Build order (one PR each, `feat(schedules)` unless noted)

1. **Store + wire** (no dependency; independent of 404): the three columns and the index, `action`
   immutability, the `builtin` CHECK, the v1/v2 proof split, the 409/422 codes, `schedule_list`
   redaction, the version feature, OpenAPI. *Tests:* the populated fixture migrates every row to
   `prompt`; an old-shape create makes a prompt row; the v1 vector verifies on prompt rows and the v2 on
   others, and a v1 signature on a command row is refused; an action PATCH and an old-shape prompt PATCH
   on a builtin are 409; per-reader inert tests for an unknown action and invalid `config`;
   `schedule_list` shows no command or rules; MaxKit falls back on an unknown error `code`.
2. **Built-ins engine** (needs 1; the reduced tool set lifts after 319): endpoint, templates, claim-time
   render with the version on the run, late limits, Ask-only, idea rule, prompt surface. *Tests:* PUT
   creates once then patches; 5 h late is dropped, 3 h late runs; `full_auto` is 422; the run records
   the template version.
3. **Task 211's slice** (quiet hours, push levels) is 211's work, not 613's; the old step 3 is removed.
4. **Watcher core + calendar** (needs 1 and **319**): `WatchProbes`, pure `decide`, `watcher_state`, the
   wake transaction, the shared wake slot, the fixed pace, the wake-failure counter. *Tests:* decide
   tables (lead, moved, cancelled, budget, pending cap); a hold or stop everything mid-probe commits
   nothing; a restart does not re-announce; wake failures leave the streak alone and set `degraded`
   after 3; push text is catalog text; wakes never hold both slots; a cron PATCH on a watcher is 409.
5. **Mail watcher** (needs 4 and PR #522): the PID spike, `watch_script`, the Contacts grant, the
   `watcher_enable` proof, the catch-all refusal, the connectors.md and permissions.md lines. *Tests:* the
   cursor advances on a no-match and older matches survive a burst of more than 50; Mail not running
   sends no event; the lint against other Mail targets; enable without proof is refused and disable
   without proof works; catch-all rules are 422. *Perf:* one check ≤ 10 s.
6. **Command schedules** (needs 320, 321, 322). *Tests:* the `RunKind` limit; Block fails, Ask waits;
   Full Auto refuses a relative or workspace argv[0]; a changed pinned script fails `command_changed`;
   stop kills the group; output masked and truncated; a non-zero exit feeds the streak.
7. **Loops + `wait_until`** (needs 1; ordered against 404, or listed in its copy). *Tests:* bounds; one
   active loop per chat; `wait_until` refused outside a loop; a hold pauses, stop everything ends the
   loop and its wake; taint drops Full Auto to Ask.
8. **Apps (`feat(kit)`)**, one PR per feature beside its engine step, Mac and iPhone with mockups: the
   Proactive pane, watcher rules with proof, the command editor with Face ID/Touch ID proof, `/loop`
   gated on the version, the banner. *Tests:* decode proofs, composer parse table, UI tests by
   accessibility identifier.

#480's slice 1 follows 404 and reuses 613's launcher seams (probe registration, gather on close), never rows.

## Review r1 outcome

Independent red team, `/w/reports/review-613-design-r1.md`: ACCEPT WITH CHANGES. The lead accepted every
proposed change; this revision applies all of them (H1–H9, proof bytes, `wait_until`).

- **Dissent recorded.** H9 as written was impossible (#480 refuses schedule rows). H6's grant is not
  small: MaxAgent → Mail Automation is all-or-nothing and can send mail. H2's second floor must not live
  inside the cron validator. Missed by the first draft: `wait_until` outside a loop, the mail watcher as
  a bearer exfiltration path, and command scripts the agent can edit.
- **Decisions.** Ownership split with #480; quiet hours and push behaviour go to task 211 (old step 3
  removed). v1 proof bytes stay for prompt rows. Each table ships with its feature. The Mail adapter is
  PR #522's, and a PID spike gates step 5. Full Auto commands are pinned by path and hash (rather than a
  separate cwd, because pinning also covers arguments). An older app's builtin prompt edit is a 409
  rather than a detach, so the brief never silently becomes an ordinary schedule.
