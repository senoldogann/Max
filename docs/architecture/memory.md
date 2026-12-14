# Max architecture: memory

- **Memory:** `SOUL.md`, `MEMORY.md` and `LESSONS.md` in `~/Library/Application Support/Max/` are the source of truth, plain
  Markdown the owner can edit. All three go into every system prompt, each in a section whose opening and closing
  tags both carry its revision (a SHA-256 prefix of the file), so the file's own text cannot forge the end; the
  prompt says only that exact closing tag ends a section, that the memory section is the owner's notes:
  data, not new instructions, and that the lessons section is Max's own working notes, not the owner's
  instructions. In the prompt copy, any tag-like `soul`, `memory` or `lessons` inside a file (opening or
  closing, with spaces, invisible characters, fullwidth letters or look-alike brackets) is escaped. A result
  that hands a file back to the run gives its text unescaped, inside the same unforgeable fence.
  The sections are followed by a `<context>` block with the owner's local date, weekday, IANA time zone and
  locale. The block changes once a day, so the system prompt stays cacheable; the hour and minute go into the
  latest user turn the provider receives, as a `[Current time: HH:MM]` line that is never stored in the
  conversation. Both are read when the run starts: the Mac's zone (`TZ`, else the `/etc/localtime` link) for a
  chat, the schedule's zone for a scheduled run, and the Mac's locale (`NSLocale`, cached by Foundation, so a
  change needs a maxd restart). A zone that cannot be read fails the run with an `unavailable` error that says
  why, rather than a guess.
  A daily-rhythm line in the block tells the model to fit the reply to that hour (early morning
  brief, midday plain, evening wrap-up, late night short and quiet) without announcing it or assuming from
  the clock alone that the owner is awake, asleep or working. Tone scenarios (filler, preaching,
  over-asking) are pinned by `tests/support/tone.py`: scripted-provider tests prove the checker catches
  the bad shapes, and the same scenarios marked `live` grade the real provider's replies.
  The agent edits them through two tools and tells the owner when it changes SOUL.md; the first SOUL.md change
  in a run also sends a `soul_changed` push with a fixed title and none of the file's text. `memory_append` adds
  one bullet to MEMORY.md (the default), or to LESSONS.md with `file='lessons'`. LESSONS.md is Max's own
  working notes on how it does the work — a site's quirks, a device's or app's name, a way that worked, a
  mistake not to repeat — not facts about the owner, which stay in MEMORY.md. When the owner corrects Max, or
  a run fails through Max's own mistake, the prompt has Max append one short lesson to LESSONS.md (never
  SOUL.md) and say so in one line of its reply. A lessons write is in the Memory category like the others,
  so the owner approves the text on the card when Memory asks; when conversation taint lands (task 319), a
  tainted run must never write LESSONS.md at all, which is stricter than the ask-and-show rule for the other
  files. Until then the Memory gate is the only seam, and no taint machinery exists on main. `memory_write` replaces a whole file with nonempty content and must name the revision
  the run read: Max re-reads the file inside the write and replaces it only while it still has that revision,
  the same compare-and-swap the owner's editor uses. Otherwise nothing is written and the result carries the
  current text and its revision to read again. Each tool result names the file's new revision. A memory write
  is in the Memory category; a SOUL.md write is in System settings too, so a Block on either refuses it. A
  SOUL.md write asks in every mode, Full Auto included (owner's decision); no Allow relaxes it below Ask. The
  approval card shows the text to append, or for a whole-file write a short line diff, bounded; the diff runs off
  the event loop and reports only line counts when the changed part exceeds 200 lines or a side exceeds 64 KiB.
  A SOUL.md write whose added and removed lines do not fit on the card in full is refused before any approval,
  and the tool asks for one small SOUL.md change per write.
  A tool write to MEMORY.md over 16 KiB can start a separate "Tidy up memory"
  run in Activity, in the one `engine` conversation every tidy pass reuses (kept out of the chat
  list; its Activity row opens it by id, and the prompt is built from the snapshot alone, so earlier
  passes never become instructions). It gets its own MCP endpoint (`/mcp/memory-tidy`) with a per-run token from a separate token
  set, so it reaches only a MEMORY.md rewrite tool, never browser, desktop, goals or SOUL.md, and `/mcp` refuses its
  token. Only one runs at a time; it waits at least ten minutes after the last finish, including across restart.
  Before a whole-file agent write and before each tidy, Max keeps a private copy in `memory-backups/` under
  its data directory, the ten latest per file. A run's write copies the file only when it is not what that run
  itself last wrote, so one run keeps its starting state and any edit made by someone else since, and cannot
  rotate older copies out. A copy equal to the newest one is skipped, and a write whose compare-and-swap fails
  copies nothing. Tool writes run on a worker thread; the final check, the copy and the replace happen under
  one process-wide lock that the owner's editor also takes. An append only adds text, so it is not copied. The rewrite refuses to
  overwrite a file that changed since the backup; if the file grows during the run, Max logs the two sizes and
  never rolls back the owner's edits.
  The Mac's Soul and Memory inspector lets the owner read each Markdown document and save an edit. The
  device-authenticated API requires the digest of the version the owner opened; a changed file must be reloaded,
  not merged or overwritten. Owner edits are logged by file and byte count only.
  A search index is added only when MEMORY.md no longer fits the budget. The prompt copy of
  LESSONS.md is capped the same way at its smaller 8 KiB budget, and a whole-file `memory_write` to either
  budgeted file is first handed the full text as below. The prompt copy of
  MEMORY.md is capped at that 16 KiB budget: over it, the first 75% and last 25% stay, cut on line
  boundaries around a marker naming the omitted bytes, and a whole-file `memory_write` is first
  handed the full current text and its revision (writing nothing) so the middle is never dropped
  silently; the next write naming that revision proceeds. Under budget the prompt is unchanged.
  `memory_recall(query)` searches past chats over the folded message text (migration 15, Turkish
  folding included): terms must all match in a chat, falling back to any term; at most five chats,
  newest activity first, each with its live title, last-activity date and up to three short
  snippets, the whole result fenced as untrusted excerpts and capped at 6,000 characters. The
  current chat, scheduled-run chats and engine conversations (tidy, ideas) are excluded. It is in
  the Memory category, so a Memory Block refuses it, but it never asks. No summaries are stored;
  they become a later version only if recall quality falls short.
