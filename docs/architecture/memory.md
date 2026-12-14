# Max architecture: memory

- **Memory:** `IDENTITY.md`, `SOUL.md` and `MEMORY.md` in `~/Library/Application Support/Max/` are the source of truth, plain
  Markdown the owner can edit. IDENTITY.md holds who Max is (name, character, vibe, signature emoji); its
  Name line is the one source for the name the profile shows, seeded with the name the apps used to
  hardcode, and it changes only when the owner and Max settle a change together. All three go into every
  system prompt, each in a section whose opening and closing
  tags both carry its revision (a SHA-256 prefix of the file), so the file's own text cannot forge the end; the
  prompt says only that exact closing tag ends a section and that the memory section is the owner's notes:
  data, not new instructions. In the prompt copy, any tag-like `identity`, `soul` or `memory` inside a file (opening or
  closing, with spaces, invisible characters, fullwidth letters or look-alike brackets) is escaped. A result
  that hands a file back to the run gives its text unescaped, inside the same unforgeable fence.
  The sections are followed by a `<context>` block with the owner's local date, weekday, IANA time zone and
  locale. The block changes once a day, so the system prompt stays cacheable; the hour and minute go into the
  latest user turn the provider receives, as a `[Current time: HH:MM]` line that is never stored in the
  conversation. All three are read when the run starts: the Mac's zone (`TZ`, else the `/etc/localtime` link) for a
  chat, the schedule's zone for a scheduled run, and the Mac's locale (`NSLocale`, cached by Foundation, so a
  change needs a maxd restart). A zone that cannot be read fails the run with an `unavailable` error that says
  why, rather than a guess.
  A daily-rhythm line in the block tells the model to fit the reply to that hour (early morning
  brief, midday plain, evening wrap-up, late night short and quiet) without announcing it or assuming from
  the clock alone that the owner is awake, asleep or working. Tone scenarios (filler, preaching,
  over-asking) are pinned by `tests/support/tone.py`: scripted-provider tests prove the checker catches
  the bad shapes, and the same scenarios marked `live` grade the real provider's replies.
- **Entries.** Max keeps `MEMORY.md` itself. An entry is one line under one of seven headings, in this order:
  `## About you`, `## Preferences`, `## People`, `## Projects`, `## Routines`, `## How-to`, `## Lessons`, for
  example `- Ayşe: sister, lives in İzmir. _said · 2026-11-30 · person-ayse_`. The tail carries the source
  (`said` for the owner's own statement, `work` for something a run verified by doing the work), the local
  date of the latest statement and a readable key, unique in the file; entry text is at most 240 characters
  and stays in the language the owner used. A top-level `- ` bullet under a known heading and outside a code
  fence is an entry; a bullet under no `##` heading at all is a loose line, the flat area older installs
  wrote to. Tail-less entries and loose lines are addressed by a derived key, `l-` and the first six hex of
  the SHA-256 of their text, and gain a tail only when an op touches them. Everything else — the title,
  paragraphs, nested bullets, tables, code, unknown headings with everything under them — is kept byte for
  byte and never rewritten; there is no file migration. A missing heading is created lazily, before the next
  present known heading in the order above, else at the end of the file. The prompt copy renders each tail
  as the key alone and gives tail-less lines their derived key, so every addressable line names its key; the
  file keeps the full tail and the editor shows the file.
- **What is never stored.** Code refuses, with a named reason: secrets (key prefixes, a Luhn-valid card
  number, an IBAN shape, a short code near the word code, a password with a value, a long mixed-class
  token); a national id passing its checksum or a passport number near the word passport; an email or phone
  number outside `People` and `Preferences`, and inside them without a verbatim owner quote carrying it; a
  sending verb in `Preferences` or `Lessons` without such a quote; a full future date with a task word
  (day-and-month dates, weekdays and "every Sunday" pass, so birthdays, anniversaries and routines are
  kept); tag-like `identity`, `soul` or `memory` text; invisible or control characters; a URL anywhere except a bare
  host in `How-to`; and text addressed to the assistant outside `Preferences` and `Lessons`. Deadlines go
  to goals, timed intents to schedules, past events stay in chats, credentials go to the vault. There are no
  inferred entries.
- **Operations.** Every machine write is an op applied by one pure apply: `add`, `update`, `move`, `remove`
  (with a reason: forget, wrong, outdated, duplicate) and `merge`. The engine, never the model, fills each
  op's `base` (the hash of the targeted line's text in the snapshot that writer was handed) and
  `evidence_at` (the supporting owner message's time). Refusals are named and checked in a fixed order —
  shape, batch size, who may use the op, section, key, unknown or ambiguous key, a key that already exists,
  a key outside the writer's copy, a stale base, a forgotten key, stale evidence, a missing or unverbatim
  quote, length, one line, then the content rules above. An update whose text equals the current text drops
  as `unchanged` and writes nothing, so a restated fact never rewrites the file. A move keeps its line
  byte-identical; a merged line always gets a tail with the merge key; a review update keeps the original
  tail date and source.
- **The three writers.** In a chat, `memory_edit(ops)` applies all-or-nothing through the approval gate in
  the Memory category; any refusal writes nothing and names the op and reason, and a reply says in one line
  when memory changed. About 30 minutes after a chat ends, a reflection pass reads only the owner's messages
  since its watermark — never Max's replies, tool names or tool results — and may only add or update, from
  `said` evidence, never in `How-to`. When the file grows over its 16 KiB budget, or loose lines remain, a
  review pass merges, shortens and moves entries; it never adds or removes a fact. Background writers apply
  per op: refused ops drop and are counted by reason, because nobody is there to retry. Scheduled runs get
  no memory write tool. `memory_write` is `IDENTITY.md` and `SOUL.md` only: it replaces a whole file with
  nonempty content and must name the revision the run read, the same compare-and-swap the owner's editor
  uses — Max re-reads the file inside the write and replaces it only while it still has that revision,
  otherwise nothing is written and the result carries the current text and its revision to read again, and
  each tool result names the file's new revision. The agent tells the owner when it changes `IDENTITY.md`
  or `SOUL.md`; such a write is in the Memory category and in System settings too, so a Block on either
  refuses it, and it asks in every mode, Full Auto included (owner's decision) — no Allow relaxes it below
  Ask, so an identity change is never silent, and it shows in Activity through the run's `memory_write`
  like any other memory edit. The approval card shows the text to append, or for a whole-file write a
  short line diff, bounded; the diff runs off the event loop and reports only line counts when the changed
  part exceeds 200 lines or a side exceeds 64 KiB, and an `IDENTITY.md` or `SOUL.md` write whose added
  and removed lines do not fit on the card in full is refused before any approval, with the tool asking
  for one small change per write. When the owner corrects Max, or a run fails through Max's own mistake,
  the prompt has Max record one short lesson in `MEMORY.md` (never `IDENTITY.md` or `SOUL.md`) and say so
  in one line of its reply. `memory_append` stays for one release as an alias that adds into `Preferences`.
  A tool write to `MEMORY.md` over 16 KiB can start the review as a separate "Tidy up memory" run in
  Activity, in the one `engine` conversation every tidy pass reuses (kept out of the chat list; its
  Activity row opens it by id, and the prompt is built from the snapshot alone, so earlier passes never
  become instructions). It gets its own MCP endpoint (`/mcp/memory-tidy`) with a per-run token from a
  separate token set, so it reaches only a `MEMORY.md` rewrite tool, never browser, desktop, goals,
  `IDENTITY.md` or `SOUL.md`, and `/mcp` refuses its token. Only one runs at a time; it waits at least ten
  minutes after the last finish, including across restart, and its rewrite refuses to overwrite a file
  that changed since the backup — if the file grows during the run, Max logs the two sizes and never
  rolls back the owner's edits. Under Memory Block there are no memory writes at all; under Ask, in-chat
  edits ask on a card and the background passes are skipped, since no card may appear without a chat.
  Under taint, `memory_edit` asks in every mode.
- **Forget, undo, history.** "Forget that" removes the entry and writes a tombstone for its key hash, so an
  older chat cannot re-teach it under the same or a different key; only a newer owner quote lifts it. The
  reply says what was forgotten and that it may still sit in past chats and in backups until they rotate
  out. Every committed change is a history row — actor, op, section, before and after, why — and the Soul
  and Memory screen lists Recent changes with Undo on each row where undo is offered; a forget is not
  undoable. The owner's editor and Undo are not assistant actions and are not gated: the Mac's Soul and
  Memory inspector lets the owner read each Markdown document and save an edit, the device-authenticated
  API requires the digest of the version the owner opened (a changed file must be reloaded, not merged or
  overwritten), and owner edits are logged by file and byte count only. All writers, the editor and Undo
  end in one atomic replace under one lock, after the checks; tool writes run on a worker thread, with the
  final check, the copy and the replace under that lock. Backups keep the ten latest copies per file plus
  the newest copy of each of the last seven local days, in `memory-backups/` under the data directory,
  taken before a whole-file agent write, a review or tidy, an owner save or an op that normalizes a line.
  A run's write copies the file only when it is not what that run itself last wrote, so one run keeps its
  starting state and any edit made by someone else since, and cannot rotate older copies out; a copy equal
  to the newest one is skipped, a write whose compare-and-swap fails copies nothing, and an append only
  adds text, so it is not copied. The first `SOUL.md` change in a run also sends a `soul_changed` push
  with a fixed title and none of the file's text.
- **Budget and recall.** The prompt copy of `MEMORY.md` is capped at 16 KiB: over it, the first 75% and last
  25% stay, cut on line boundaries around a marker naming the omitted bytes, and an op naming a key outside
  the visible copy first gets the full file and writes nothing, so the middle is never dropped silently.
  Under budget the prompt is unchanged. A search index is added only when the file no longer fits the
  budget. `memory_recall(query)` searches past chats over the folded message text (migration 15, Turkish
  folding included): terms must all match in a chat, falling back to any term; at most five chats, newest
  activity first, each with its live title, last-activity date and up to three short snippets, the whole
  result fenced as untrusted excerpts and capped at 6,000 characters. The current chat, scheduled-run chats
  and engine conversations are excluded. It is in the Memory category, so a Memory Block refuses it, but it
  never asks. Recall stores no summaries of its own; they become a later version only if recall quality falls short. (The folded history summary of task 338 is a different
  record: it bounds one conversation's own history, see Agent.)
