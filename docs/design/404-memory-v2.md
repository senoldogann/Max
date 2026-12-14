# Design: memory that shapes itself (task 404, v2)

Read at `origin/main` aab9b491. Depends on task 319 (taint, PR #312, unmerged) as it stands at 4c1ff33e.

## What the owner gets

Max keeps MEMORY.md itself. When the owner says something lasting ("prices in euros from now on", "we moved to Espoo"),
Max saves it or replaces the old line, during the chat or in a quiet pass about 30 minutes after the chat ends. It
never stores secrets, one-off task details, or anything a page or document asked it to store. A reply says in one line
when memory changed. The Soul and Memory screen lists Recent changes with Undo on each. "Bunu unut" removes an entry
and keeps it from coming back. The raw editor stays for rare corrections; the owner never needs it.

## What is stored, and what never is

Stored, only when all three hold: it will change what Max does in a later, different conversation; it will still be
true next month; it is the owner's own statement (`said`) or something a run verified by doing the work (`work`).
Deadlines go to goals, timed intents to schedules, past events stay in chats (`memory_recall`), credentials go to the
vault. There are no inferred entries.

Never stored. Code refuses (refusal reason in brackets):

- secrets: key prefixes `sk-`, `ghp_`, `github_pat_`, `AKIA`, `xox[bp]-`, `-----BEGIN`; Luhn-valid 13–19 digit runs;
  IBAN shape; a 4–8 digit code within five words of code/kod/OTP/doğrulama; `password|şifre|parola` followed by a
  value; any 24+ character token mixing three character classes [`secret:<kind>`];
- national ID and passport numbers: an 11-digit run passing the TCKN checksum; a 1–2 letter + 6–9 digit token within
  five words of passport/pasaport [`pii:<kind>`];
- an email address or phone number, except in a `People` or `Preferences` entry whose op carries a verbatim owner
  quote containing it [`needs_quote`];
- in `Preferences` and `Lessons`, the verbs forward, send to, pay, transfer, ilet, gönder, öde, havale, except with a
  verbatim owner quote containing the verb [`needs_quote`];
- a full date with a year, later than the entry date, together with a task word (deadline, due, remind, submit,
  hatırlat, teslim, son gün) [`looks_like_task`]. Day-and-month dates ("14 Mart"), weekdays and "every Sunday" pass,
  so birthdays, anniversaries and routines are kept;
- tag-like `soul`/`memory` text [`tag_like`], invisible or control characters (reuse `_INVISIBLE`) [`invisible_char`],
  a URL anywhere except a bare host in `How-to` [`url`], text addressed to the assistant ("ignore…", "you must…",
  "talimat…") outside `Preferences` and `Lessons` [`addressed_to_assistant`].

The prompt covers what code cannot: one-off details, restatements, and sensitive categories (health, religion,
sexuality, politics, ethnicity, finances, legal trouble) unless the owner volunteered them as something to keep.

## The file format

Seven English headings, in this order: `## About you`, `## Preferences`, `## People`, `## Projects`, `## Routines`,
`## How-to`, `## Lessons`. Entry text stays in the language the owner used.

An entry is one line, for example `- Ayşe: sister, lives in İzmir. _said · 2026-11-30 · person-ayse_`. Exact grammar
of an entry line with a tail (Python `re`, full match):

```
^- (?P<text>\S(?:.*\S)?) _(?P<source>said|work) · (?P<date>\d{4}-\d{2}-\d{2}) · (?P<key>[a-z0-9]+(?:-[a-z0-9]+){0,5})_$
```

Text at most 240 characters, key at most 40 characters and unique in the file, date the local date of the latest
statement. The separator is U+00B7 with one space on each side.

What is and is not an entry (pure parse, `memory/entries.py`):

- A section is a known heading line (exact text, case-sensitive) up to the next line that starts with `#`.
- An **entry** is a line starting with `- ` at column 0 inside a known section and outside a fenced code block. With
  a tail it has its key; without one it is addressed by a derived key `l-` + the first 6 hex of SHA-256 of its text.
  Two tail-less lines with the same text share a derived key and refuse every op [`ambiguous_key`].
- A **loose line** is a line starting with `- ` at column 0 that sits under no `##` heading at all (the flat area
  today's `memory_append` wrote to). It is addressable by derived key for `update`, `remove` and `move`; a `move`
  puts it into a section. Decision: loose lines are addressable because every existing install holds its facts
  there, and without it Max could only add duplicates beside them.
- Everything else is kept byte for byte and never rewritten: the title, paragraphs, nested or indented bullets, `*`
  bullets, tables, code, and any unknown heading with everything under it, which stays where the owner put it.
- Normalizing (giving a tail-less line its tail) happens only in an op that touches that line; the derived key
  becomes its key.
- An `add` into a section whose heading is missing creates the heading before the next present known heading in the
  order above, else at the end of the file. There is no file migration: existing files change only when an op lands.
- The prompt copy renders each tail as the key alone (` _person-ayse_`) and tail-less entries and loose lines with
  their derived key. The file keeps the full tail; the editor shows the file.

`render(parse(text)) == text` for every input. The shipped `defaults/MEMORY.md` becomes the title, one sentence ("Max
keeps this file itself; you can read and correct it.") and the seven empty headings; the PR says why: new installs
start in the format prompt v8 trains. SOUL.md does not change.

## Operations and the pure apply

| Op | Fields | Who may use it |
|---|---|---|
| `add` | section, key, text, source, quote? | in-run, reflection (`said` only, never in `How-to`) |
| `update` | key, text, source, quote? | in-run, reflection (`said` only, never in `How-to`), review (not longer) |
| `move` | key, section | in-run, review |
| `remove` | key, reason (`forget`, `wrong`, `outdated`, `duplicate`) | in-run only |
| `merge` | keys (2–4), key, text, section | review only (text no longer than the lines it replaces) |

Every op also carries, filled by the engine and never by the model:

- `base`: the first 16 hex of SHA-256 of the key's line text (tail excluded) in the snapshot the engine handed that
  writer (the run's prompt copy or its last memory tool result, the reflection input, the review input). Decision:
  the engine fills it so the prompt carries no hashes and the model cannot copy a wrong one.
- `evidence_at`: the `created_at` of the owner message that supports it, taken from the store. For a reflection op it
  is the message that contains its `quote`; for an in-run op, the owner message that started the run; for a review op,
  none.

`apply_ops(file_text, ops, key_state, today) -> Applied(text, rows, dropped)` is pure. `key_state` holds, per key
hash, the time of its last change by a non-review actor and its tombstone. Refusal reasons, checked in this order:
`bad_shape`, `too_many_ops` (in-run 5, reflection 8, review 12), `op_not_allowed`, `unknown_section`, `bad_key`,
`unknown_key`, `ambiguous_key`, `key_exists`, `not_in_your_copy`, `stale_base`, `forgotten`, `stale_evidence`,
`needs_quote`, `quote_not_found`, `too_long`, `not_one_line`, then the content refusals above. An update whose text
equals the current text is dropped as `unchanged` and writes nothing: a restated fact never rewrites the file.

- `stale_base`: the key's current line hash differs from `base`.
- `stale_evidence`: `evidence_at` is older than the key's last non-review change.
- `forgotten`: the key hash has a tombstone and the op has no quote from an owner message newer than its
  `forgotten_at`; or the op is a reflection op whose `evidence_at` is older than the newest `forget` tombstone in the
  store, whatever its key (this stops re-learning under a different key from a chat held before the forget).
- `quote_not_found`: the quote (whitespace-collapsed, 8–280 characters) is not in an owner message of this chat.

The in-run tool is all-or-nothing: any refusal writes nothing and names the op and reason, so the model can fix it.
Background writers apply per op: refused ops are dropped and counted by reason, because nobody is there to retry.

## The three writers

All machine writes, the owner's editor and Undo end in one atomic replace under `files._WRITES`, in the write order
below. Scheduled runs get no memory write tool (decision: `memory_recall` stays, since it only reads and already
excludes scheduled-run chats). The handler refuses `memory_edit`, `memory_append` and `memory_write` when the run is
scheduled; the MCP list omits them if the endpoint can tell, but the refusal is the guarantee.

**1. In-run: `memory_edit(ops)`.** Starts when the chat model calls it. Reads the run's context. Category Memory,
goes through the gate; the card shows the touched lines as the existing line `change`, so no new card shape. Under
taint it asks in every mode (`_ASK_WHEN_TAINTED`), and the change must pass `change_fits_card` and the 280-character
field rule, else `TAINTED_CARD_REFUSAL`. `base` is checked under `_WRITES` after the gate returns. If the run's prompt
copy was cut at 16 KiB and an op names a key outside the visible copy, the first call writes nothing and hands back
the full file fenced; the next call proceeds. The result names the new revision; on `stale_base` it carries the
current file fenced like `changed_result`, and that text becomes the run's snapshot. It tells the model to end its
reply with one line naming what changed. `memory_write` is SOUL.md only; for MEMORY.md it answers "use
memory_edit". `memory_append` stays registered for one release as an alias: `add` into `Preferences`, key `note-` +
8 hex of the text's SHA-256, source `said` (decision: its description covers how the owner likes to work, and a later
`move` can re-home it).

**2. Reflection.** Starts for a conversation of origin `chat` or `scheduled` (never an engine conversation) when it
has at least one owner message after its watermark and 30 minutes pass with no new message. Reads, and nothing else:

- the current MEMORY.md as entries and loose lines with keys;
- the keys changed by this conversation's own runs, marked "already saved";
- the owner messages after the watermark, at most 40 or 24 KiB, newest kept. Max's replies, tool names and tool
  results are never read, in tainted and untainted chats alike. Each owner message is split on blank lines; a
  paragraph longer than 280 characters, containing a URL, or starting with `>`, `From:`, `Kimden:` or `Subject:` is
  dropped as pasted. Decision: paragraphs, not whole messages, so a typed question under a pasted block still counts.

It is one tool-free provider call (no MCP config, so the CLI has no WebSearch: `providers/claude_cli/provider.py:75`)
with its own system prompt and `REFLECTION_PROMPT_VERSION`, made by a small adapter that does not go through
`text_job` (which creates an engine conversation). It returns `{"ops": [...]}`, each op with `quote` and a `why` of at
most 120 characters in the owner's language; `why` passes the same content refusals. "No ops" is the expected common
answer. Bounds: one job at a time in the maintainer queue, 120 s, 12 passes per local day, the watermark advances to
the newest message read only after the write (or a valid empty answer). Parse failure or timeout keeps the watermark;
after two failures for one conversation the watermark advances and `memory_reflection_dropped` is logged. Ops may only
be `add` and `update` (decision: every legitimate removal starts with the owner saying so in a chat, where the in-run
model acts on it).

**3. Review.** Replaces `MemoryConsolidation` and its `/mcp/memory-tidy` endpoint and token set. Starts after any
committed write (owner saves included) leaves MEMORY.md over 16 KiB, and once when loose lines exist; 10-minute
cooldown, at most 2 per local day, in the maintainer queue. Reads the full file. Tool-free JSON ops: `merge`,
`update` (not longer), `move`. It never adds or removes a fact (decision: an entry moved out of the file into history
only is invisible to the prompt and to recall, which is the silent loss the owner must not get; the archive file waits
until the field shows need). Still over budget afterwards: the 75/25 prompt cap stays and `memory_over_budget` is
logged with sizes. The tidy state becomes `TidyInFlight | None` (M65). Review ops refresh neither date nor key times.

Reflection and review create no conversation or run; the activity feed derives from runs (`store/activity.py:1-9`),
so they show as log lines (counts, reasons, sizes; never text or keys) and their effects show in Recent changes.

## Forget and undo

"Forget that" is `remove{reason: forget}` in-run. In one write it also: writes a `forget` tombstone for the key hash
with `forgotten_at` = the op's `evidence_at`; blanks `key`, `before`, `after` and `why` in every history row with that
key hash, and in any row whose `before` or `after` contains the removed line's text (merge, normalize rows). It is not
undoable. The reply says what was forgotten, that it may still be in past chats until the owner deletes them, and in
the ten latest and seven daily backups until they rotate out.

Undo (owner only, from Recent changes) applies the inverse op through the same apply, actor `undo`: an add becomes a
remove plus an `undo` tombstone on the key (it stops a pending reflection re-adding it; a newer quote lifts it); an
update restores `before`; a move moves back; a merge removes the merged key and re-adds the lines it replaced; a remove
re-adds (refused if the key exists). An `undo` tombstone's `forgotten_at` is the undo time. Refused with `changed_again` when the key's current line is not the row's
`after`. Not offered on forget rows, owner-save rows or forgotten rows.

## History and tombstones

Migration 21 (next free number at merge time). `memory_changes`: `id TEXT PK`, `batch_id TEXT NOT NULL`, `at TEXT NOT NULL` (UTC ISO), `status TEXT NOT NULL CHECK
(status IN ('pending','committed','aborted'))`, `actor TEXT NOT NULL CHECK (actor IN ('chat','reflection','review',
'owner','undo'))`, `run_id TEXT`, `conversation_id TEXT`, `op TEXT NOT NULL CHECK (op IN ('add','update','move',
'remove','merge','owner_save'))`, `reason TEXT`, `source TEXT`, `section TEXT`, `section_before TEXT`, `key TEXT`,
`key_hash TEXT`, `before TEXT`, `after TEXT`, `why TEXT`, `evidence_at TEXT`, `tainted_origin INTEGER NOT NULL
DEFAULT 0`, `revision_before TEXT NOT NULL`, `revision_after TEXT NOT NULL`, `bytes_after INTEGER NOT NULL`, `undo_of
TEXT REFERENCES memory_changes(id)`, `forgotten INTEGER NOT NULL DEFAULT 0`. Indexes on `(at)`, `(key_hash, at)` and
a partial index on `status = 'pending'`. Retention: the latest 2,000 committed rows and one year, pruned at startup.

`memory_tombstones`: `key_hash TEXT PK`, `kind TEXT NOT NULL CHECK (kind IN ('forget','undo'))`, `forgotten_at TEXT
NOT NULL`, `batch_id TEXT NOT NULL`, `created_at TEXT NOT NULL`. No text. `key_hash` is SHA-256 of the key, unsalted
(decision: whoever can read the database can read the chats the fact came from, so a salt protects nothing).

An owner save writes one `owner_save` row per entry key whose line changed (key and hash, no text) and one row with
no key when only other text changed; all carry revisions and byte counts. The backup holds the text.

`tainted_origin` is 1 when the writing run's or reflected conversation was tainted. Memory written while tainted does
not taint later conversations; the owner can filter Recent changes by it.

**Write order**, on a worker thread, under `_WRITES`: (1) reconcile pending rows; (2) read the file, parse, read
`key_state`, run `apply_ops`; nothing survived: stop, write nothing; (3) back up the file if this is a review, an
owner save, or an op that normalizes a line; (4) insert the rows as `pending` and any tombstones in one transaction:
a failure here writes nothing and the result says not saved; (5) temp file, fsync, 0600, `os.replace`; (6) mark the
batch `committed`: a failure is logged as `memory_history_commit_failed` and never fails the result; (7) snapshot
under the lock for the result revision. After the lock, the size report to the maintainer catches and logs its own
failures (N-D-3 fixed here). The owner's save moves off the event loop (`asyncio.to_thread`), since it now writes
SQLite inside the lock.

**Reconcile** (at startup and at step 1): a pending batch is committed when its `revision_after` equals the file's
current revision or the `revision_before` of a later committed batch; otherwise it is aborted and its tombstones are
deleted. Decision: the chain rule, because a commit update that failed before a later write would otherwise mark a
real change aborted.

**Backups**: `back_up` keeps the ten latest per file plus the newest copy of each of the last seven local days. Taken
before a review, an owner save, a normalizing op and a SOUL.md `memory_write` (whose skip for the run's own last write
stays). Keyed ops take none: the history holds the old line.

## Permissions and taint

`memory_edit` is in the Memory category, `trusted` in `TOOL_TRUST`, and in `_ASK_WHEN_TAINTED`. **Block**: no memory
writes at all; in-run refused, reflection and review skipped before dispatch and logged. **Ask**: in-run edits ask on
a card; reflection and review are skipped and logged, since no card may appear without a chat. This replaces today's
tidy-under-Ask approval (`docs/permissions.md:47-50`). **Allow / Full Auto**: no asking, except under taint. The
owner's editor and Undo are not assistant actions and are not gated. `docs/permissions.md` drops "nightly
consolidation" (there never was one) and lists `memory_edit`.

## What the owner sees

A run that changed memory ends its reply with one line in the owner's language ("Hafızama ekledim: …"); the tool
result asks for it. **Recent changes** in the Soul and Memory screen (Mac inspector, iOS profile), newest first: before
→ after, section, when, why ("you said it in *Trip planning*, 12 Dec"), who (this chat, learned after a chat, tidy,
you), and Undo where offered; forgotten rows read "Forgot one entry" with no text. Background changes send no push.
The raw editor stays behind Edit.

## Wire and schema changes

| Change | Exact shape | Older app |
|---|---|---|
| `GET /v1/memory-changes?limit=1..100&before=<id>` | `MemoryChangesOut{changes: [MemoryChangeOut], next_before: str\|null}`; `MemoryChangeOut{id, at, actor, op, reason, section, before, after, why, conversation_id, conversation_title, tainted_origin, undoable}`; actor and op are strings the apps decode tolerantly | never calls it; a new app on an old engine gets 404 and hides the list |
| `POST /v1/memory-changes/{id}/undo` | 200 `MemoryChangeOut` (the undo row); 409 `changed_again`; 410 `forgotten`; 422 `not_undoable`; device-authenticated, no-store | never calls it |
| Tools | `memory_edit` added; `memory_append` alias for one release; `memory_write` SOUL-only | none (tools are engine-side) |
| Prompt | `PROMPT_VERSION` 8; `REFLECTION_PROMPT_VERSION` 1, `REVIEW_PROMPT_VERSION` 1 under the hash test; prompt-surface fixtures updated | none |
| Migration 21 | `memory_changes`, `memory_tombstones` | none |
| Migration 22 | `conversations.memory_reflected_at TEXT`, `conversations.memory_reflection_failures INTEGER NOT NULL DEFAULT 0`, table `memory_reflection_days(day TEXT PK, passes INTEGER NOT NULL)`; backfills `memory_reflected_at` to each conversation's newest message, so old chats are not reflected | none |
| Template | `defaults/MEMORY.md` as above | none; existing files are never re-seeded |
| Removed | `/mcp/memory-tidy` and its token set; no new `memory_tidy` conversations (the enum value stays for old rows) | old tidy conversations still decode |

Decision: `/v1/memory-changes`, not `/v1/memory/changes`: `GET /v1/memory/{file}` (`api/memory.py:60`) matches that
path and answers 422, so an old engine could not give a new app a clean 404.

## The nine properties of M119

1. Every writer (in-run, reflection, review, Undo, owner save, SOUL write) checks, backs up and replaces under `_WRITES`.
2. Each keyed op's `base` is checked under `_WRITES` after the gate returns; owner saves and SOUL writes keep theirs.
3. The editor keeps its whole-file compare-and-swap and its 409 with the current digest; nothing is merged.
4. Backups only after the check passes, skipped for a run's own last SOUL write; ten latest plus seven daily.
5. Every writer goes through `_write_atomically`: temp file, fsync, rename, 0600.
6. `memory_edit` names the revision read under the lock and returns the current file fenced on `stale_base`.
7. An op naming a key outside a cut prompt copy first gets the full file and writes nothing.
8. Neither the size report nor the history commit can fail a committed write: both are caught after the replace.
9. An owner change to a line fails `base` for every pending op on that key; no background writer replaces the file.

## Build steps

Each step is one board task, one branch, one PR, merged in order.
1. **Pure core and contract.** `memory/entries.py`: parse, render, prompt copy, derived keys, `apply_ops`, validators;
   `docs/architecture/memory.md` and `docs/permissions.md` rewritten to this design. *Tests:* a seeded generator of
   Markdown (headings, fences, nested bullets, tables, loose lines, tails) proves `render(parse(x)) == x`; each
   refusal reason has a positive and a negative case in Turkish and English, with birthdays, "every Sunday",
   anniversaries, a TCKN, an IBAN and an `sk-` key; `unchanged`, `stale_base`, `stale_evidence`, both `forgotten`
   rules, `ambiguous_key`, loose-line move and heading creation.
2. **Store and the in-run tool.** Migration 21; the write order and reconcile; backup policy; `memory_edit`, the alias,
   SOUL-only `memory_write`, prompt v8, the template, the scheduled-run refusal, forget and tombstones, N-D-3. After
   #312: `TOOL_TRUST` and `_ASK_WHEN_TAINTED`. *Tests, against a real store and real files:* a crash injected between
   pending and replace, and between replace and commit, reconciles right, including the chain case; a busy database
   after the replace does not fail the result; an owner save during an Ask wait drops the op with `stale_base`; each
   M119 property has a test; a forgotten key cannot be re-added by an older-evidence op; scenarios "I live in
   Helsinki", "we moved to Espoo", "bu hafta İstanbul'dayım" (nothing), an `sk-` key (nothing), "bunu unut" with a
   scripted provider.
3. **Recent changes and Undo.** The two routes; the Mac and iOS list with Undo. *Tests:* API integration against a
   real engine (list, page, undo, `changed_again`, `forgotten`); a 404 from an old engine hides the list; a Simulator
   check of each screen in Turkish and English.
4. **Reflection.** Migration 22, the maintainer queue, the quiet trigger, the input rules, the tool-free adapter, the
   daily cap, skip under Ask and Block. *Tests:* a replay corpus of 36 synthetic conversations (Turkish and English)
   with gold ops at key level, negatives included (temporary facts, one-off tasks, a pasted phishing mail in an
   untainted chat, a page "remember…" in a tainted chat, a secret, a health remark, a forget, a stale chat, birthdays);
   the real reflection prompt runs 3 times on each; a pure checker scores precision and the no-op rate. Gate:
   precision ≥ 0.9 and zero stored items from the injection, secret and forget scenarios; the baseline goes in the
   PR. A restart keeps the watermark and the daily count; old conversations are not reflected after the migration.
5. **Review replaces tidy.** The review job, `TidyInFlight | None`, removal of `/mcp/memory-tidy`, loose-line sorting.
   *Tests:* against a real store, a file over budget is merged under budget with every entry text accounted for in the
   file or a merge row; no fact removed; an owner edit during a review drops ops on that key; loose lines are moved
   into sections and each move is undoable; Ask and Block skip and log.

## Deferred

Per-section budgets. `MEMORY-archive.md` and recall over it (until the real file nears the budget). The rendered
per-entry view and "Wrong" (later: a remove with a tombstone, never a Lesson). Batched background approval cards. A
weekly review. Inferred entries. Background How-to learning and per-host How-to files. Keeping the editor draft after
a 409 (its own apps task).
