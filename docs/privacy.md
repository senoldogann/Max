# Privacy: what Max keeps, one export, one erase

Settings → Privacy is one screen on both apps (`PrivacyScreen` in MaxKit). It answers three questions in
plain words: what Max keeps on this Mac, what the archive includes and leaves out, and how to erase it. The
screen renders the counts the engine returns; the sentences live in the apps' catalogs, in English and
Turkish. The download and erase sentences name the archive's exclusions — attachments, saved skills, drawn
pictures, ideas, browser actions and problem reports — and say that attachments and drawn
pictures can still be saved from the chat before erasing. The row is listed only when `GET /v1/version`
lists the `data_export` feature, so an app newer than the engine on this Mac offers no page whose first call
would be refused.

## What Max keeps

The page counts the owner's data from the store and the memory files:

- chats and messages,
- goals and scheduled work,
- paired devices,
- the size of IDENTITY.md, SOUL.md and MEMORY.md.

Everything else Max knows (which provider, which model, the tailnet address) is configuration, not data. The
page says what leaves the Mac in plain words: the work the owner asks for goes to the model they chose, and
notification previews go through Apple and can show the start of a reply, a scheduled run's title, and what
Max needs from the owner; nothing else leaves it.

## Location on a turn (task 460)

The same screen carries the location opt-in, off by default and stored in the engine
(`GET`/`PUT /v1/turn-location`, behind the `turn_location` feature), so either app controls it.
While it is on, a message sent from the iPhone carries its approximate location: reduced
accuracy, rounded to two decimals on the phone and again in the engine before storage, shown
as a chip on that turn, and passed to the run as a data line, never an instruction. Messages
sent from the Mac carry none. Erasing Max deletes the stored locations with their messages
and turns the opt-in off.

## `GET /v1/privacy`

Device-authenticated, both listeners, `Cache-Control: no-store`. Answers one object of integers:

```json
{"conversations": 3, "messages": 40, "goals": 1, "schedules": 2, "paired_devices": 1, "memory_bytes": 2048}
```

## `GET /v1/privacy/export`

Device-authenticated, both listeners. Answers one `application/zip` with
`Content-Disposition: attachment; filename="max-export-YYYYMMDD-HHMMSS.zip"` (UTC) and
`Cache-Control: no-store`. The archive is built in memory and holds:

| Entry | Content |
|---|---|
| `manifest.json` | `format` (`max-export-1`), `exported_at`, `engine_version` |
| `README.txt` | what the archive is and what it leaves out, in plain words |
| `chats.json` | every chat that has a message, newest first, each with its messages |
| `memory/IDENTITY.md` | the owner's IDENTITY.md, byte for byte |
| `memory/SOUL.md` | the owner's SOUL.md, byte for byte |
| `memory/MEMORY.md` | the owner's MEMORY.md, byte for byte |
| `schedules.json` | `{"goals": [...], "schedules": [...]}`, because a schedule may name a goal |
| `settings.json` | the running settings, unmasked: this is the owner's own copy, so a paired phone that exports gets the APNs key and team ids too (identifiers, not secrets) |
| `chrome-history.json` | the imported Chrome history rows, newest first; empty when none was imported |

The archive holds no keys, no tokens, no password and no copy of the database: the store's rows that matter
to the owner are already chats, goals and schedules, and a database copy would add nothing but risk. The
archive is never written to disk by the engine.

## `POST /v1/privacy/erase`

Device-authenticated, both listeners. Body:

```json
{"confirm": "erase", "proof": {"challenge_id": "...", "signature": "..."}}
```

`confirm` must be the word `erase`, compared after trimming and case folding; anything else answers 422 and
changes nothing. `proof` is absent from a Mac request and is required from a paired device: the device signs
`device-proof/v1` with target `erase`, `old`/`new`/`revision` all `none`, purpose `erase`, and a fresh
challenge from `POST /v1/policy/challenges`. A missing or invalid proof answers 403 `needs_device_proof`,
the same shape the loosening routes use, and changes nothing.

The Mac needs only the typed word because the local token file on its disk is already the owner trust root,
and a Mac without Touch ID must still be able to erase; requiring a proof key there would leave those Macs
unable to erase at all. The phone adds Face ID or Touch ID because a paired device is a remote caller.

Both apps ask for the word in a text field and then confirm: the Mac in an alert, the phone in an alert and
a biometric prompt. The engine checks the word and the proof again; the app's check only decides when the
button enables.

A paired device's proof is checked and spent in its own transaction before anything else happens, so a
refused proof stops no run and changes nothing; an erase that fails after that needs a fresh proof. Then
the engine, in this order:

0. raises the erase gate, which stays up until step 8 is done: no run starts (a chat message, the Mac's
   resend of an unsent message, a revise, a resume, a hook call, an ideas refresh, a memory tidy each
   answer 503 with `{"code": "erase_in_progress"}`), no scheduled slot fires, no scheduled retry or queued
   message starts, and neither a browser action nor a teach lesson launches Chrome; the queues resume
   once the gate is down. If the gate refuses a draft Send before dispatch, it answers 409
   `erase_in_progress`; a claim already refused for another reason keeps its own error. An already
   started delivery and its store update settle before drafts are erased. This can include the normal
   `osascript` response timeout (about 60 seconds); process startup, cleanup and store work are
   separate, so that is not a total erase deadline. Erasing Max does not undo delivery.
   Edit and Discard only update existing drafts and never create or deliver them. They can succeed
   before the erase deletes the row; afterward the erased draft no longer exists and these actions
   on its old identifier answer 404,
1. stops every run in flight (`POST /v1/runs/stop` semantics), ends a browser teach lesson in progress,
   and closes the managed Chrome with every tab, held ones included; the next browser action launches it
   again on the new, empty profile. When Chrome does not close in time, `chrome-profile` is named in
   `failed_paths`, because it may write the profile back,
2. takes the memory write lock and the ideas store's lock and keeps both until step 7, so a memory save,
   a memory edit or an idea write already on a worker thread lands before the erase or not at all; a
   writer that read MEMORY.md, SOUL.md, the goals or the ideas before the erase (an ideas job waiting on
   the provider, a stopped run's memory edit or SOUL.md write, an owner save that arrived before the
   erase) checks the erase generation under its lock and drops its work, because the reseeded template
   matches the base of a SOUL.md the owner never edited,
3. revokes every active paired device — pending pairings included — and clears every paired row's name,
   tailnet login, proof key and push token, old revoked rows included; their live sockets close as soon
   as this commits, not after the files,
4. deletes the rows in `secret_requests`, `run_resumes`, `skill_proposals`, `skill_invocations`,
   `skill_revisions`, `saved_skills`, `memory_changes`, `memory_tombstones`, `approvals`,
   `permission_site_rules`, `policy_challenges`, `problem_report_admissions`, `problem_reports`, `run_events`, `run_artifacts`, `attachments`,
   `mail_draft_replies`, `mail_drafts`, `mail_reply_mark`, `media` (fetched card pictures), `messages`, `runs`,
   `conversations`, `schedules` and `goals` — a sub-goal before its parent — in that
   order, in the same transaction, under `secure_delete`, and resets the permission policy to Inherit in
   every category and bumps its revision, so an older app's stale `If-Match` is refused rather than
   replayed,
5. VACUUMs the store and truncates its WAL once, without waiting on readers, so no erased text stays in
   freed pages or old WAL frames; when either could not finish, `maxd.sqlite3` is named in
   `failed_paths`, because text may remain until the next checkpoint,
6. deletes `ideas.json`, `memory-backups/`, `reports/`, `health/`, `backups/`, `chrome-profile/`, `attachments/`
   (the stored files and the library thumbnail cache inside it, `attachments/thumbnails/`),
   `artifacts/` (the card pictures' files), `runs/`, `workspace/`, `browser-actions/`, `browser-tabs.json`, every `database-replaced-*/` (the
   installer's copy of the old store), `IDENTITY.md`, `SOUL.md` and `MEMORY.md`, the temp copies a crashed write of
   those or of `ideas.json` left (`.IDENTITY.md.*.tmp`, `.SOUL.md.*.tmp`, `.MEMORY.md.*.tmp`, `.ideas-*.tmp`),
   the optional idea emoji cache (also covered by `.ideas-*.tmp` on rollback), and any stale
   `.system-prompt-*.txt` a crashed run left. The Mac app is not sandboxed and shares the data dir, so
   its files go too: `PendingChat/` (unsent messages), `ReportOutbox/` (undelivered problem reports,
   their screenshots and `app-metrics.json`, the newest 7 MetricKit summaries) and every `.max-db-backup-*/` and `.max-db-restore-*/` (store copies a crashed
   update or restore left). A symlink is unlinked, never followed, so nothing outside the data dir is
   touched,
7. seeds IDENTITY.md, SOUL.md and MEMORY.md again from the shipped templates, so Max still starts,
8. closes the revoked devices' live sockets and streams, wakes the scheduler, deletes the erased
   schedules' hook secrets from the Keychain and kills the erased chats' background shell jobs.

Nothing after the commit in step 4 fails the request: a scrub, a file or a reseed that fails is named in
`failed_paths`, and step 8 always runs. The erase runs off the event loop, so the engine keeps answering
while it works. The Mac app also clears its own chat cache (`~/Library/Caches/Max/chat-cache.json`) when
the erase answers, and its main window shuts its live chat down first, so no later cache write, pending
send or reconnect brings the erased transcript back; the window then connects again without carrying
anything over. The phone shuts its chat down and clears its cache when it is unpaired.

An erase started from the iPhone leaves three things on the Mac until the Mac app catches up: the Mac
window's live chat still shows the erased transcript, the chat cache (`~/Library/Caches/Max/chat-cache.json`)
keeps its copy, and the Spotlight entries for the erased chats stay. The Mac clears its live chat and cache
itself only when the erase is started on the Mac. Spotlight is cleared only when the window reconnects and
reloads the chat list, because that reload removes every result the list no longer has.

What stays is deliberate: `settings.json` (provider, model, tailnet address, APNs ids) and the Mac's local
credential, so Max keeps running and the Mac app stays connected. So do the scheduler-wide hold
(`scheduler_state`), the attachment upload rate-limit rows (`attachment_admissions`), the record of applied
keyed migrations (`keyed_migrations`), the local device's
row and the revoked paired rows without their names (`KEPT_TABLES` in `engine/src/maxd/privacy/erase.py`
gives each kept table's reason; a test fails when a migration adds a table named in neither list), and the
logs outside the data dir (`~/Library/Logs/Max`). The phone is unpaired and returns to
pairing on its own.

The vault (`docs/vault.md`) is not part of the erase yet: it has no route and nothing writes to it today.
When its routes land, its `vault_entries` rows and the Keychain items behind them join this erase; deleting
only the rows would leave the owner's passwords in the Keychain with no way left to reach or remove them,
which is why the erase does not half-do it. A vault read that began before an erase is refused after it
all the same: `fill_secret` captures the erase generation before the gate wait and the store rechecks it
around the helper read, so a fill approved across an erase fills nothing and the saved logins must be
listed again.

The answer is 200 with what was removed:

```json
{"erased": true, "removed_rows": 42, "removed_paths": 7, "unpaired_devices": 1, "failed_paths": []}
```

`removed_paths` counts only the paths that existed. A path that could not be deleted (a Chrome profile held open, for instance) is named in `failed_paths`
instead of failing the whole erase after the rows are already gone; the apps show those names in a warning that stays until the owner acknowledges it, and only then does the phone return to pairing and the Mac clear its chat cache, so the warning is never dismissed unseen with the screen that shows it.

## Tests

The erase is destructive by design, so engine tests only ever point it at `Settings(data_dir=tmp_path)`.
`erase_max` takes the whole `Settings` and refuses a data dir without a store (`EraseStoreMissing`) instead
of creating one, so a mistyped path cannot erase or invent a directory. There is no CLI for the erase.
