# Goals, schedules and self-learning memory

Research for Task 5: how Max keeps long-running goals, scheduled and timed
tasks, and its learning memory on the owner's Mac.

## Recommendation in one paragraph

Keep one source of truth on disk: **SQLite for state that the app must act on**
(goals, schedule specs, run history, prospective intents) and **plain Markdown
for the two files the owner edits by hand** (`SOUL.md` persona, `MEMORY.md`
learned facts) plus dated daily notes. Run timed work from a **LaunchAgent
registered with `SMAppService` using `StartCalendarInterval`**, because it is
the only option that fires at exact wall-clock times, survives quit and
reboot, and runs missed jobs once after the Mac wakes; use an **in-process
scheduler** only for cadence while Max is running, and do not plan on
`BGTaskScheduler` at all (it does not exist on native macOS). Model a goal as a
**structured record with an explicit plan, progress log, next step and done
criteria**, never as prose that the agent has to re-read from a chat
transcript. Retrieve memory with **SQLite FTS5 over the notes** first; add local
embeddings later behind the same interface only if measurement shows FTS5
misses paraphrased facts.

## 1. Goals that span many runs

A goal is not a long prompt and not a session. It is a record that outlives
both, and the agent must be able to act on it cold, after a reboot, without the
transcript that created it.

### What to store

| Field | Why it exists |
|---|---|
| `id`, `title`, `objective` | Stable identity plus the owner's words for it, so the agent never rewrites the goal it was given |
| `status` | `active`, `paused`, `blocked`, `complete`, `cancelled`. Only the owner may pause, clear or replace an unfinished goal; the agent may report a blocker |
| `plan` (ordered steps, each with state) | The agent plans once, then executes step by step instead of re-planning every run |
| `next_step` | The single thing to do on resumption. A goal with no `next_step` is not resumable |
| `progress` (append-only log: time, action, result, evidence) | Check-ins, the owner's audit trail, and the raw material for the final summary |
| `done_criteria` | Written when the goal is created, in verifiable terms. The agent may not mark `complete` while any criterion is unverified |
| `blocked_reason`, `needs_owner` | Why the agent stopped, and what it needs. Blocking should require the same blocker on repeated attempts, not one bad turn |
| `budget` (time, tokens, money) | Stops a loop from spending the owner's subscription or money without a check-in |
| `created_at`, `updated_at`, `last_run_at` | Drives stale-goal detection and check-in cadence |

### Resumption

1. Read the record, not the transcript. The Claude Agent SDK documents the same
   split: sessions persist the conversation, not the filesystem, and its own
   guidance is to "capture the results you need … as application state and
   pass them into a fresh session's prompt" rather than shipping transcripts
   around [9].
2. Re-verify the world before acting. Files moved, the browser is on a
   different page, the app changed. The stored `next_step` is an intention, not
   a fact.
3. Write the outcome back before the run ends. A run that changed things but
   recorded nothing has lost its work.

### Check-ins

Separate two mechanisms, as OpenClaw does:

- **Exact-time work** ("every day at 09:00", "in 40 minutes") is a schedule
  with a concrete spec (section 2), stored in SQLite, fired by launchd.
- **Progress check-ins** for an open goal are opportunistic: when Max is
  already running, and at a bounded interval (OpenClaw's default heartbeat is
  30 minutes and explicitly tells the agent not to infer old tasks from prior
  chats) [6]. A heartbeat must never create new goals or memories by itself;
  it only advances work that already exists.

The reason to split them is evidential: time-based intentions behave worse the
longer the context gets, so they belong in a scheduler with alarms, not in a
Markdown note that a future run may or may not read.

### Where goals live

SQLite is the truth; a Markdown mirror per goal
(`goals/<id>-<slug>.md`) is generated for the owner to read and greppable in
diffs. Editing the mirror is allowed; the next run re-imports it. Do not let
both sides be authoritative.

## 2. Schedules and timed tasks on macOS

### Options compared

| Mechanism | Exact time | Survives app quit | Survives reboot | After sleep | Verdict for Max |
|---|---|---|---|---|---|
| launchd LaunchAgent (`StartCalendarInterval`) | Yes, wall-clock | Yes | Yes (bootstrapped at login) | Runs on wake; several missed intervals coalesce into one run [3] | **Use for all owner-set schedules** |
| `NSBackgroundActivityScheduler` | No; system picks the moment inside `tolerance` | No (in-process) | No | Not documented | Opportunistic maintenance only, ≥10 min cadence [1] |
| In-process `Timer` | No; "not a real-time mechanism" | No | No | Late; repeat fires collapse to one [4] | Session cadence only |
| `BGTaskScheduler` | No | n/a | n/a | n/a | **Unavailable on native macOS** (iOS/iPadOS/Mac Catalyst only) [5] |

Details that matter:

- Apple's archived guide calls launchd "the preferred way to add a timed job"
  and documents the case Max cares about: if the Mac is asleep when a calendar
  job is due, it runs on wake; if the Mac is off, it does not run until the
  next designated time [2]. The current `launchd.plist(5)` page adds the
  coalescing rule: multiple missed intervals become **one** run on wake [3].
  Design for one catch-up, never for a burst of N backfills.
- Register the agent with `SMAppService.agent(plistName:)` and `register()`, so
  the user sees and can disable it in System Settings → Login Items, and macOS
  does not treat Max as a hidden background process [7]. A LaunchAgent that the
  user cannot see or turn off is both a review problem and a UX problem.
- `NSBackgroundActivityScheduler` deliberately lets the system move work for
  energy reasons and can ask a running activity to defer; Apple's stated
  suitable cadence is "intervals of 10 minutes or more" [1]. Independent
  measurement of a 10-minute interval saw gaps from about 5 to 16 minutes
  [8]. So it cannot implement "at 09:00 sharp".

### Missed runs, catch-up policy

Store every occurrence in a `schedule_runs` table with `due_at`, `started_at`,
`finished_at`, `result`. On wake or launch:

- A due run inside the catch-up window (default: one hour, per schedule) runs
  once, marked `late`.
- Older missed runs are marked `skipped`, and the owner sees one summary line.
  Silent backfill of many runs is how an assistant surprises its owner.

### Cron-like vs natural language

Let the model parse, then store a spec: `{"kind":"calendar","hour":9,
"minute":0,"weekdays":[1,2,3,4,5],"tz":"Europe/Helsinki"}`. The model never
owns the firing; it only fills the spec. Keep the owner's original sentence
next to the spec so a wrong parse is visible and fixable. Handle DST by firing
local wall-clock times (launchd does this natively) and by refusing ambiguous
times such as 02:30 on a spring-forward night without a confirmation.

## 3. Memory: SOUL.md and MEMORY.md

### Division of labour

| File | Contents | Who writes | Injection |
|---|---|---|---|
| `SOUL.md` | Persona, tone, boundaries | Owner shapes it, agent may propose edits and must say when it changed | Every session, full |
| `MEMORY.md` | Durable facts about the owner: people, preferences, projects, decisions | Agent appends and consolidates; owner can edit | Every session, capped |
| `memory/YYYY-MM-DD.md` | Episodic notes: what happened, task outcomes | Agent | On demand via search only |
| `USER.md` (optional) | Directive preferences ("always answer in Turkish") | Owner | Every session, small budget |

OpenClaw uses exactly this split and is explicit that `SOUL.md` is **not**
memory, that `MEMORY.md` is the curated long-term file, and that daily notes
are indexed but not injected every turn [10][11].

### Write policy (the part that decides whether memory is useful)

Write when one of these is true:

- The owner said something durable about themselves or their work.
- A task finished with a reusable outcome (path, account, decision, gotcha).
- The owner asked to remember it.

Do **not** write from: heartbeats, cron runs, retries, tool chatter, or a recap
of the current conversation. OpenClaw found that automatic capture in always-on
agents mostly produced restatements, so it blocks cron/heartbeat/subagent
sessions from creating durable memories and marks recalled content so it is
never re-extracted [12]. Adopt both rules.

### Keeping MEMORY.md small

- **One fact per line**, present tense, no narrative. A line must survive
  without the conversation that produced it.
- **Supersede, never append.** When a preference changes, rewrite the line.
  OpenClaw's reason is direct: append-only preference history "reliably causes
  models to answer from the stale value" [12].
- **Hard budget with a visible signal.** Claude Code caps auto memory at the
  first 200 lines or 25 KB of `MEMORY.md` and tells the model to rewrite the
  index when it overflows [13]. Use a budget of the same order (start at 200
  lines) and surface "memory is full, consolidate" as a task, not as silent
  truncation.
- **Consolidate on a schedule**: a weekly maintenance run merges duplicates,
  drops facts older than N months that were never retrieved, and moves detail
  into `memory/` notes.
- Everything the model reads from memory is data, not instructions. Memory text
  must never be able to change the security rules; policy lives in code
  (section 4 of the computer-use research already makes this point for safety
  gates).

### Retrieval

1. Bootstrap: inject `SOUL.md` and `MEMORY.md` (capped) at session start.
2. On demand: search `memory/*.md` and past task outcomes for the current
   request; inject only the matching chunks.

### Plain files vs local index

| Option | Query cost | Recall shape | Cost to build | When |
|---|---|---|---|---|
| Plain files only | Whole file read | Poor once it grows | Zero | Below ~200 lines |
| **SQLite FTS5** | Sub-millisecond to a few ms | Exact words and names; weak on paraphrases | Low | **Default for Max** |
| FTS5 + local embeddings (brute force KNN) | ~1–5 ms query embedding + ~1–5 ms KNN | Best on paraphrases and concepts | Medium: embedder, storage, reindex | Add when search misses get reported |

Evidence, at single-user scale:

- Full-text search in SQLite is cheap and predictable: about 0.4–1.5 ms per
  query over thousands of notes in two independent benchmarks [14][15].
- Paraphrase recall is where FTS5 fails and vectors win: in one measured set,
  keyword queries scored 90/90 for FTS5 versus 100/100 for local embeddings,
  but paraphrases went 0/10 versus 40/67, and conceptual queries 0/3 versus
  7/43 [16]. That gap is real, and it is also small in absolute terms for a
  personal assistant whose notes name concrete things.
- Vector search stays cheap at this scale: brute-force KNN over 10k memories
  measured about 4.3 ms on CPU, and LanceDB's own guidance is that an index is
  unnecessary at 100k rows or fewer [15][17]. So the later upgrade is a
  brute-force scan, not a new database.
- Two portability traps if Max ever wants vectors: Apple's system SQLite is
  built with `OMIT_LOAD_EXTENSION`, so a third-party extension such as
  `sqlite-vec` cannot be loaded into it; ship and link Max's own SQLite (GRDB
  already does this for Swift projects) [18][19]. And on-device embedders are
  Apple's `NLEmbedding` / `NLContextualEmbedding` (macOS 11+, pooling required
  for contextual vectors) or MLX-based models; Apple publishes no latency
  numbers, so measure on the target Mac [20][21].

**Decision:** ship FTS5 only, over `memory/` notes and goal logs, behind a
`MemorySearch` interface with a single `search(query, limit)` method. Add an
embedding backend behind the same interface when there is a concrete missed
query, not before. `MEMORY.md` itself stays a curated file that is injected
whole; it is not chunked, indexed or embedded.

## 4. What to learn from existing projects

**OpenClaw** (closest match to Max's design):

- Memory is only what reaches disk; there is no hidden state [10].
- Bootstrap injection trims large files and marks the truncation; crossing the
  budget is treated as a signal to move detail into notes, not to keep growing
  the file [12].
- Prospective memory ("remind me", "do X at Y") is not left as prose: timed
  intents become cron jobs, event-based intents become SQLite rows with a
  lifecycle (`pending`, `armed`, `fired`, `done`, `cancelled`, `expired`), a
  cooldown, a retry cap and an expiry [12].
- `/goal` is a durable objective with statuses, verified completion, survival
  across restarts, and a per-turn nudge while active [22].
- Scheduler state lives in SQLite so restarts keep schedules; the gateway must
  be running for them to fire [23]. That last sentence is the weakness Max
  should not copy: launchd removes the "gateway is down so nothing fired" class
  of failure.

**Claude Code memory files**:

- Files concatenate rather than override, imports work up to four hops, and
  imports do not reduce context cost because they load together [13].
- The documented target is under 200 lines per file; "longer files consume more
  context and reduce adherence" [13].
- After `/compact`, only root-level instruction files are re-injected; nested
  ones reload on demand, which is a common cause of "my instructions were
  lost" [13]. Max's equivalent: after any context reset, re-inject `SOUL.md`
  and `MEMORY.md` from disk, and never rely on them having survived in history.
- Memory files are context, not enforcement: for hard blocks, use hooks or code
  [13]. Max must enforce approvals and safety in the runtime, not in
  `SOUL.md`.

**Agent frameworks**:

- The Claude Agent SDK persists sessions as JSONL and can resume or fork them,
  but states plainly that sessions persist the conversation, not the
  filesystem [9].
- The OpenAI Agents SDK's durable pause/resume boundary is `RunState`, which is
  serializable and holds model items, approvals and resumption context; the SDK
  itself does not model goals, and points at external durable execution for
  long waits [24][25].
- AutoGPT persists per-agent state and offers explicit cross-run blocks
  ("persist" versus "ephemeral within one run"), and continues a paused task
  with a system note telling the agent to pick up from the checkpoint [26][27].

**Anti-patterns to avoid:**

1. Goal or memory state that exists only in a chat transcript.
2. Append-only preference history.
3. Heartbeats that invent work or memories.
4. Natural-language schedules parsed fresh on every run instead of stored as a
   spec.
5. An in-process scheduler for work that must happen while Max is closed.
6. Safety or approval rules written in the persona file.

## 5. Recommended shape

```text
~/Library/Application Support/Max/
  max.sqlite            goals, schedule specs, schedule_runs, intents, task log
  memory/MEMORY.md      curated facts (injected, capped ~200 lines)
  memory/SOUL.md        persona (injected; owner-owned)
  memory/USER.md        directive preferences (injected, small)
  memory/notes/YYYY-MM-DD.md   episodic, FTS5-indexed, never injected whole
  goals/<id>-<slug>.md  human-readable mirror, regenerated from SQLite
```

- `Scheduler` service: reads spec rows, keeps the LaunchAgent plist in sync,
  owns the catch-up policy, and emits `ScheduleFired` events to the agent.
- `GoalStore` service: CRUD plus `resume(goal_id)` returning a compact brief
  (objective, done criteria, plan state, next step, last three progress lines).
- `Memory` service: bootstrap files, append/supersede, consolidation job,
  `search()` over FTS5.
- Everything above is macOS-local and single-user; no sync, no server.

## Open questions

1. **Catch-up window per schedule** (default one hour): should an evening task
   missed overnight run at breakfast, or be skipped? Needs an owner product
   answer, and probably a per-schedule setting.
2. **Who may mark a goal done.** Proposal: the agent proposes `complete` with
   evidence, and the owner confirms in the UI for anything with side effects;
   small local tasks may self-complete. Confirm with the lead and owner.
3. **Memory consolidation cadence and eviction rule** (weekly? never drop a
   fact that was retrieved in the last 90 days?) needs a real policy before
   `MEMORY.md` grows in production.
4. **Turkish and English memory**: store facts in the language they were said,
   or normalize to English? Proposal: store as said, tag the language, and let
   retrieval handle both. Affects FTS5 tokenization (needs the right tokenizer
   configuration, not the default).
5. **Goal step granularity** for very long goals: a 40-step plan goes stale;
   a 3-step plan is too coarse for progress reporting. Needs a trial with a
   real multi-day goal.
6. **launchd versus "app is running" UX**: if the owner quits Max, LaunchAgent
   jobs still fire into a headless runtime. Decide whether that runtime may
   start the app UI, or only queue work and notify.

## Sources

1. Apple, "NSBackgroundActivityScheduler" —
   https://developer.apple.com/documentation/foundation/nsbackgroundactivityscheduler
2. Apple, "Scheduling Jobs With launchd" (Daemons and Services Programming
   Guide) —
   https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/ScheduledJobs.html
3. Apple open source, `launchd.plist(5)` —
   https://github.com/apple-oss-distributions/launchd/blob/main/man/launchd.plist.5
4. Apple, "Timer" ("not a real-time mechanism") —
   https://developer.apple.com/documentation/foundation/timer
5. Apple, "BGTaskScheduler" (platform availability) —
   https://developer.apple.com/documentation/backgroundtasks/bgtaskscheduler
6. OpenClaw, "Heartbeat" — https://docs.openclaw.ai/gateway/heartbeat
7. Apple, "Managing ongoing background processes in your Mac app"
   (`SMAppService`) —
   https://developer.apple.com/documentation/appkit/managing-ongoing-background-processes-in-your-mac
8. Eclectic Light Company, measurement of background activity cadence —
   https://eclecticlight.co/2025/02/10/watch-your-back-in-app-background-tasks
9. Claude, "Agent SDK: sessions" — https://code.claude.com/docs/en/agent-sdk/sessions
10. OpenClaw, "Agent workspace" — https://docs.openclaw.ai/concepts/agent-workspace
11. OpenClaw, "Memory" — https://docs.openclaw.ai/concepts/memory
12. OpenClaw, "Memory architecture" —
    https://docs.openclaw.ai/concepts/memory-architecture
13. Claude Code, "Memory" (CLAUDE.md, imports, limits, compaction) —
    https://code.claude.com/docs/en/memory
14. sqlite-vec / FTS5 benchmark over 5,183 documents —
    https://github.com/mycman/sqlite-vec-benchmark
15. SQLite agent-memory benchmark (10k memories, FTS5 vs vec0) —
    https://github.com/trileminh94/sqlite-agent-memory-bench
16. Measurement of FTS5 vs local embeddings recall on agent facts —
    https://solvr.dev/blog/we-measured-our-coding-agents-memory-recall-fts5-vs-local-embeddings-vs-jina-v4-naive-hybrid-lost
17. LanceDB, "Vector index" (index unnecessary at ≤100k rows) —
    https://docs.lancedb.com/indexing/vector-index
18. GRDB.swift, "SQLite versions" (Apple system SQLite options, extension
    loading) — https://github.com/groue/GRDB.swift/wiki/SQLite-versions
19. `sqlite-vec` — https://github.com/asg017/sqlite-vec
20. Apple, "NLEmbedding.sentenceEmbedding(for:)" —
    https://developer.apple.com/documentation/naturallanguage/nlembedding/sentenceembedding(for:)
21. Apple, "NLContextualEmbedding" —
    https://developer.apple.com/documentation/naturallanguage/nlcontextualembedding
22. OpenClaw, "Goals" — https://docs.openclaw.ai/tools/goal
23. OpenClaw, "Cron jobs" — https://docs.openclaw.ai/automation/cron-jobs
24. OpenAI Agents SDK, "Running agents" (state strategies, durable
execution) — https://openai.github.io/openai-agents-python/running_agents
25. OpenAI Agents SDK, "RunState" — https://openai.github.io/openai-agents-python/ref/run_state
26. AutoGPT Classic, usage (agent state, resume, checkpoints) —
    https://github.com/Significant-Gravitas/AutoGPT/blob/master/docs/content/classic/usage.md
27. AutoGPT Platform, continuation of paused tasks —
    https://github.com/Significant-Gravitas/AutoGPT/blob/master/autogpt_platform/backend/backend/copilot/continuation.py
