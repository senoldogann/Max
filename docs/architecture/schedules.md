# Max architecture: schedules and ideas

- **Goals and schedules:** a goal has a title, category, status (`tracking`, `active`, `done`), a one-line progress
  note the agent updates, and zero or more schedules. A schedule is cron or one-off and declares whether it needs
  the desktop. Missed runs while the Mac slept run once on wake, within a late limit: a cron slot more than 12 hours late is dropped and the next slot runs instead, and a one-off more than 7 days late is skipped, with the skip recorded as a `too_late` Activity row. Each run is an ordinary run with the schedule's
  approval mode and provider, and the schedule's own `model` and `effort` when it names them (a schedule
  left them out follows settings; see [Providers](providers.md)). The device-token-protected `/v1/goals` and `/v1/schedules` endpoints manage both
  records. Setting a goal to `done` records its actual previous status, even across a restart. Reopening uses
  that status; a goal already completed before history was recorded (or created done) reopens as `active`.
  Patching the title or note on a completed goal does not change that history. Goal hierarchy is optional:
  `parent_id` can link to an existing goal, and an explicit null detaches it. A goal cannot parent itself or
  an ancestor, and invalid changes write nothing. Remove or detach subgoals and unlink or remove schedules
  before deleting the parent. Completing, reopening or detaching a goal does not modify any other goal
  or any schedule. One-off times are stored in UTC. Cron uses five
  numeric fields in the schedule's IANA timezone: a local minute DST skips runs at the next valid minute
  (every skipped minute of that hour collapses to that one run), and repeated minutes
  run once at their earlier occurrence. A new schedule whose body names no timezone gets the Mac's own
  zone, never UTC by default; if that zone cannot be read the request gets a 503 with the reason. A cron whose
  wall-clock slots come closer than 15 minutes is refused (`cron_too_frequent`), in the ideas flow's proposals
  too, and at most 20 schedules may be on at once (`too_many_enabled_schedules`; a one-off that already fired
  never fires again and holds no place, task 734); both codes are what the apps
  localize. A scheduled run's provider prompt carries a firing frame ("This is a scheduled run firing now; do
  the task, do not set up a schedule.") that is never stored in its conversation; it marks only the
  newest turn. A conversation's `kind` (`chat`, `schedule`, `engine`) is stored at creation, and
  the API `origin` maps from the kind, so a scheduled run inside an owner chat never turns that
  chat `scheduled`. Every schedule runs in one home chat (`schedules.conversation_id`, task 566):
  a one-off an owner run creates in chat X runs in X, so a reminder fires where it was set and the
  chat stays the cold-connect main chat; everything else — recurring schedules, schedules created
  from Settings or an idea, and schedules another scheduled run creates — gets a dedicated
  `schedule` chat created with the schedule (even while it starts switched off), titled with the
  prompt's short line because schedules have no name, and the tool result names that chat in the
  origin chat. Engine jobs never become a home. The home never moves on a patch; deleting the home
  chat nulls the pointer (`ON DELETE SET NULL`, and the delete still refuses a queued or running
  run) and the next run creates a fresh dedicated chat and stores it. Schedules from before home
  chats keep a null pointer, with no backfill, and get a dedicated home on their next run. A
  scheduled run's user turn is stored with `kind = scheduled_event`, exposed as the message's
  open `kind` field under the `schedule_home_chat` version feature, as is the schedule's optional
  `conversation_id`; API stays 3. A scheduler-wide hold, `GET` and `PUT /v1/schedules/hold`, pauses every schedule at once and
  survives a restart: while it is on the scheduler starts nothing, built-in checks included, and each
  schedule keeps its own on/off state. Releasing it fires only the latest missed slot, like a wake.
  A hold that cannot be read counts as on (the tick is logged) rather than starting work the owner
  paused. Creating, editing or deleting a schedule wakes the scheduler immediately.
  It also checks at least once a minute while the Mac is awake. An error in one schedule is logged without
  stopping the others. After sleep or a restart, it starts only the latest missed slot. Switching a cron schedule on, or changing its
  cron, time zone or kind, spends every slot up to that moment, so the first slot after the change is the first
  to run; a paused one-off whose time has passed still runs late when it is switched on. At most one run of a
  schedule is in flight at a time: a slot due while its schedule's previous run still runs waits like a slot
  behind a full queue, keeping only its newest slot, and Stop everything records a waiting slot as skipped,
  which consumes it, so it starts neither as a side effect of stopping nor at the next tick, while the
  schedule stays on and later slots run. Each slot's prompt and run are stored together in the home chat before the model is invoked, as a
  `queued` run claimed through the chat queue, so a scheduled run waits behind an owner run in the
  same chat and keeps the schedule's own approval mode at claim, whatever the chat's mode is. A
  slot is consumed when its row is stored, so if starting that run then fails the slot does not
  fire again: a scheduled run starts at most once. The one exception is a cut-off run's
  retry (task 333): a scheduled run a restart, a provider error or the watchdog cut off retries once, 15 s later, in the same conversation with
  the resume note, only when it made no outward call and is not itself a resume. An expired
  owner hold is never retried automatically, even across a restart; the owner may resume it by hand.
  The retry is
  claimed in `run_resumes` before its timer starts, so a restart inside the delay re-arms it and
  it still happens once only; with an outward call there is no automatic retry and the owner
  resumes by hand. When the retry fires it re-checks that the cut-off run is still the newest in
  its chat; if anything ran there since (the owner, another slot), it is skipped, the claim is
  marked spent with `skipped = 'chat_moved_on'`, and nothing re-runs the old task. The chat
  claim rechecks this before starting a queued automatic retry after Hold; a valid scheduled
  retry always uses the original turn, never a later owner message. There is no
  retry under OpenCode Go. Stop everything spends pending retries and eligible watchdog endings
  it joins, without turning off their schedules or preventing manual Resume.
  The retry is a second run of the consumed slot, never a second slot, and its
  outcome feeds the failure streak like any scheduled run. A failure to store the row leaves
  the slot unconsumed for the next tick. The timezone and desktop need are read at claim time, so a locked
  or sleeping display fails the claim, and a schedule deleted while its run waited leaves the
  system zone and no desktop check. A scheduled run holds its scheduled-concurrency slot from
  store time until it ends, queue wait included; a run claimed after a restart is tracked from its
  claim. A manual Resume of a scheduled run is accepted durably, but claims only after the
  scheduled queue reserves a place for its schedule. Waiting resumes survive restart. Provider history is bounded: the last five scheduled turns, its own included, plus
  the owner messages between them; an owner run still sees its whole chat. Pushes for a scheduled
  run (finished, blocked, failed, switched off, and an approval it waits on) carry the run id and
  the home conversation id, and a Feed title comes from the run's own stored user message, matched
  by `run_id`, not from a neighbouring owner message. While a schedule is
  blocked on a provider mismatch, missed cron occurrences collapse to the latest one; the earlier ones do
  not run when the provider matches again. A stored schedule whose provider no longer matches the
  configured one is skipped without consuming its slot and lists a `blocked`; when the provider
  matches again the skipped slot runs at the next tick, so a one-off runs late rather than never, up to the 7-day limit above. An `ask_risky` schedule keeps that
  mode, and so does its dedicated chat, so a follow-up there waits for the owner's decision on each
  risky action instead of running it as `full_auto`.
- **Run now and run history (task 541):** `POST /v1/schedules/{id}/run` runs one schedule once now through the
  ordinary scheduled path, in its home chat and at its own approval mode, sharing the scheduled queue. It claims no
  slot, so the schedule's next slot still fires. It is refused while the scheduler hold is on, while the schedule is
  off or blocked on the provider; it answers the run id when started, or `queued` when it waits its turn.
  `GET /v1/schedules/{id}/runs?limit=N` lists that schedule's runs newest first, at most 100. Both routes sit
  behind the `schedule_run_now` version feature.
- **Agent schedules (task 326):** the agent's `schedule_list`, `schedule_create` and `schedule_delete`
  sit on the same store and validation as the routes (cron gap, future one-off, the enabled cap,
  home chat). Create and delete ask on a card in every mode, even Full Auto: a schedule runs the agent
  unattended later, so it has the blast radius of a command, and until conversation taint (task 319)
  lands every chat counts as tainted. The card's rows show the whole prompt, exact and split across
  rows, then when it runs (the cron or local time and the zone) and its approval mode, under the category's generic title (a new title kind
  waits until a stable tag lists `title_key` among the fields older apps read openly); create is under System settings until task 320's
  `run_commands` category exists, delete under Delete. An approved schedule starts switched on, pinned
  to the configured provider, and is stored with `created_by = 'agent'` and the chat it came from in
  `source_conversation_id` (`ON DELETE SET NULL`); every other schedule, older ones included, reads
  `created_by = 'owner'`. The apps show "Max created this" on its row and treat it like any other
  schedule. An agent's schedule is always `ask_risky`: a `full_auto` one from the agent is refused
  with an error, in every chat mode, Full Auto included, and the store refuses it too. Only the owner's
  own route, with a device proof, creates or switches a schedule to Full Auto; the card approval never
  stands in for that proof. The agent's prompt is at most 2000 characters (the owner's routes keep
  8192), so the card can show all of it; a longer one is refused with an error naming both lengths.
  The agent keeps at most 10 active schedules of its own (switched on and not a one-off that already
  fired), half the owner's 20 enabled (counted the same way), so it can never fill them; one more is refused with an error
  naming the cap. The scheduler picks a new
  schedule up at its next check, within a minute. A scheduled run's create still asks, and waits on
  the card like any scheduled approval.
- **Feed and ideas:** `GET /v1/feed?limit=N` lists finished scheduled runs, newest first. It derives titles
  from the original schedule prompt and summarizes the run's last text-bearing model turn, not its
  earlier narrated steps or later messages in the same chat. `title_kind` says whether a title is the run's
  prompt or the engine's own fallback when no prompt is left; the apps format the fallback from their catalog,
  and `title` keeps the English text for older clients. A row without its `title_kind` still fails to decode;
  a `title_kind` the apps do not know reads as unknown and shows the row's title as it arrived (see Versions). The Claude CLI stream puts a blank line
  between model turns in chat and marks the first text delta of each later turn for the Feed. Runs
  recorded without turn markers keep their existing summaries.
  Ideas come from active goals and MEMORY.md through the configured provider, without tools, in the
  one `engine` conversation every ideas pass reuses, kept out of the chat list. The built-in
  check can start one visible Activity run per local day after 09:00 in the Mac's zone; it skips a fresh
  install with no goals or personal memory; a failing check is logged at most once a UTC day. `POST
  /v1/ideas/refresh` starts or joins one run and returns its id, or a 503 with the reason when the zone
  cannot be read. The job gets the same `<context>` block as a run and writes recurring ideas' crons in that zone;
  each idea keeps the zone it was written in (ideas stored before zones were kept were written in UTC).
  The Ideas list publishes only validated batches and keeps up to 20 suggestions in a private local file.
  A model may choose one fully qualified Unicode emoji per suggestion. Invalid and missing emoji stay unset.
  The list API returns the emoji or null. Private decorations are kept by idea ID outside the original
  ideas file so an older engine can still open that file. Missing or damaged decorations do not hide ideas.
  Dismissing an idea removes it and keeps a hash of its kind, prompt (case and spacing ignored) and cron,
  the latest 500 of them, so a later batch cannot bring it back. Accepting a chat starts it with approvals
  for risky actions. Accepting a recurring idea saves a disabled schedule in the idea's zone for the owner
  to review; no model-proposed schedule starts on its own.
  One idea is built in: a morning summary schedule at 08:30 in the Mac's zone, in Turkish for a Turkish locale and
  English otherwise. The scheduler heartbeat offers it at most once a local day, with no provider, goals or memory
  needed, unless it is open, was dismissed in either language, or a schedule is already a morning summary (the
  starter itself, or a daily cron at a 05:00–11:59 hour whose prompt asks for a summary, brief or digest).
  Accepting it is like any recurring idea: a disabled `ask_risky` schedule. An accepted starter counts as
  dismissed, so it is never offered again, even after the owner deletes its schedule.
  The apps do not accept: tapping an idea, the built-in one included, puts its title and why in the chat
  composer for the owner to edit and send, and dismisses the idea so it is not offered again.

- **Nightly health (task 619):** on the first scheduler check at or after 03:00 in the
  Mac's local time, Max saves the same aggregate counts as `maxd --health-report` to
  `health/latest.json` in its data directory. It keeps only the latest snapshot
  (private directory and file), at most once per local date even after restart.
  Hold pauses it; after a wake or resume later that day, it catches up once.
  Erase removes the file and any interrupted write. The bounded Claude Code version
  checks are the same as in the local health report. No chat, upload, notification,
  model call, or repair is started by this check.
