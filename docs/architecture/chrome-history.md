# Chrome history import (planned, task 375)

Owner decision (2026-12-10): import passwords, history, sessions and cookies from the owner's
Chrome. Cookies are done, passwords and cards are the vault (`docs/vault.md`), and that note
says history import is a separate, non-secret design. This is that design. Nothing here is
built yet.

History is not a secret like a password, but it is sensitive: it says what the owner read,
searched and worried about. So it never enters the vault or the Keychain, it is imported only
on its own consent tick, and the model reaches it only through a search tool, a few rows at
a time.

## What Max uses it for, and the one tool

The use is recall: "the page about X I saw last week", reopening a page the owner found
before, and answering from what the owner already read instead of searching the web again.
It is not for building a profile of the owner, and Max does not read it unasked: no
background summaries, no memory writes from history on its own (a memory write in a
conversation that read history asks anyway, under the taint rules below).

One tool, `history_search(query, limit)`:

- `query` matches title and host/path; an empty query returns the most recent pages.
- `limit` defaults to 10 and is capped at 20, so a call returns at most 20 rows of
  title, address, last-visited date and visit count.
- The whole history is never put in the prompt, and there is no bulk-read tool: the rows a
  search returns are the only history a provider ever sees, and only in a conversation
  where the owner (or a task the owner set) asked something that needed it.

## Where it is stored, how far back, refresh

- The engine's one SQLite store, a new `chrome_history` table: address, title,
  last-visited, visit count, imported-at, source profile. Plain rows and a `LIKE` search;
  no FTS table until size proves one is needed. The choice is reversible (drop the table),
  so it needs no special review.
- Only `http`/`https` pages from the last 90 days, at most the 20,000 most recent. The
  stored address is scheme, host and path: the query string and fragment are dropped at
  import, because they carry tokens, search terms and one-time links. The cost is that a
  reopened page may land on its plain address instead of the exact view; that trade is
  deliberate, and the title is kept so the page is still findable.
- `chrome://`, extension, `file://` and other non-web addresses are skipped and counted.
- Refresh is a manual re-import from Settings, replacing the snapshot in one transaction
  (delete, then insert). There is no background watcher: reading needs Chrome closed
  (below), and Chrome is usually open, so an automatic refresh would mostly fail or,
  worse, tempt a live read. The import screen shows when the snapshot was taken and how
  many pages it holds, so staleness is visible.

## Reading Chrome's database

The same closed-Chrome rule as the vault import (`docs/vault.md`, section (c)): check the
`SingletonLock` pid in the profile directory (reuse the check in
`engine/src/maxd/browser/profile/import_cookies.py`); if Chrome is running, refuse with
"quit Chrome and retry" — never kill it, never copy a live database.

With Chrome closed, copy the profile's `History` file to a temporary file, open the copy
read-only, read the `urls` table (`url`, `title`, `visit_count`, `last_visit_time`, which
is microseconds since 1601 and is converted at import), then delete the copy. The copy
keeps Max's reads and any journal recovery away from the owner's real profile. No
decryption is involved: history addresses and titles are plaintext, which is exactly why
the consent and the storage rules above carry the weight.

## Consent

In the Mac consent flow of vault step 7, history is its own tick, separate from cookies,
passwords, cards and addresses, and off by default. Ticking passwords never ticks history.
The plain-language warning under the tick:

> Max will keep a copy of the pages you visited in Chrome (titles and addresses, last
> 90 days) on this Mac, so it can find a page again when you ask. When it searches, the
> matching titles and addresses are sent to the AI provider like other chat content. You
> can delete the copy at any time in Settings.

The import report lists counts only: pages imported, skipped by reason, and the date
range. Titles and addresses are never in the report or any log.

## Privacy: provider, logs, deletion

- Provider: only the rows one `history_search` call returns (at most 20), in that
  conversation. Nothing is sent at import time.
- Logs and trail: the tool name and the result count. The query and the returned titles
  and addresses are not logged, because the query itself says what the owner is looking
  for.
- Deletion: Settings → Privacy lists "Imported Chrome history" with its page count and
  snapshot date, and a Delete button that removes every row. The owner-data export
  includes the rows (they are the owner's data) and the erase route removes them with
  everything else. Deleting also turns the consent tick off, so a later vault import does
  not quietly bring history back; bringing it back is a fresh tick and a fresh import.

## History text is untrusted (taint)

A page title is text a stranger's site chose, so history rows are untrusted content under
the taint rules (`docs/architecture/hands.md`, task 319): `history_search` joins
`TAINT_SOURCE_TOOLS`, and a conversation that has read history is tainted from then on —
shell commands and memory writes ask, as after reading a web page. The address is no
safer than the title: a lookalike host in history proves nothing about where Max should
sign in, and the vault's origin binding is unchanged by a history row.

## Build tasks that follow

On the board before this task closes, in this order:

1. Import and store: closed-Chrome read, the table, the consent tick and warning, the
   counts-only report, manual re-import replacing the snapshot.
2. `history_search` with the cap above, added to the taint sources, with a canary test
   that a planted title appears in no log or trail.
3. Privacy surface: the Settings → Privacy row and Delete, export includes the rows,
   erase removes them.
