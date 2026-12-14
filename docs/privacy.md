# Privacy: what Max keeps, one export, one erase

Settings → Privacy is one screen on both apps (`PrivacyScreen` in MaxKit). It answers three questions in
plain words: what Max keeps on this Mac, how to download all of it, and how to erase it. The screen renders
the counts the engine returns; the sentences live in the apps' catalogs, in English and Turkish. The row is
listed only when `GET /v1/version` lists the `data_export` feature, so an app newer than the engine on this
Mac offers no page whose first call would be refused.

## What Max keeps

The page counts the owner's data from the store and the memory files:

- chats and messages,
- goals and scheduled work,
- paired devices,
- the size of SOUL.md and MEMORY.md.

Everything else Max knows (which provider, which model, the tailnet address) is configuration, not data. The
page says so in one sentence: the work the owner asks for goes to the model they chose, and nothing else
leaves the Mac.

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
| `README.txt` | what the archive is, in plain words |
| `chats.json` | every chat that has a message, oldest first, each with its messages |
| `memory/SOUL.md` | the owner's SOUL.md, byte for byte |
| `memory/MEMORY.md` | the owner's MEMORY.md, byte for byte |
| `schedules.json` | `{"goals": [...], "schedules": [...]}`, because a schedule may name a goal |
| `settings.json` | the running settings, unmasked: this is the owner's own copy |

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

On success the engine, in this order:

1. stops every run in flight (`POST /v1/runs/stop` semantics),
2. revokes every paired device — pending pairings included — and clears its proof key and push token,
3. deletes the rows in `secret_requests`, `run_resumes`, `skill_proposals`, `skill_invocations`,
   `skill_revisions`, `saved_skills`, `memory_changes`, `memory_tombstones`, `approvals`,
   `policy_challenges`, `problem_report_admissions`, `problem_reports`, `run_events`, `attachments`,
   `messages`, `runs`, `conversations`, `schedules` and `goals` — a sub-goal before its parent — in that
   order, in one transaction with the proof check, under `secure_delete`; then VACUUMs the store and
   truncates its WAL, so no erased text stays in freed pages or old WAL frames (a busy store is logged,
   not failed),
4. resets the permission policy to Inherit in every category and bumps its revision, so an older app's
   stale `If-Match` is refused rather than replayed,
5. deletes `ideas.json`, `memory-backups/`, `reports/`, `backups/`, `chrome-profile/`, `attachments/`,
   `runs/`, `workspace/`, `browser-actions/`, `browser-tabs.json`, every `database-replaced-*/` (the
   installer's copy of the old store), `SOUL.md` and `MEMORY.md`, the temp copies a crashed write of
   those or of `ideas.json` left (`.SOUL.md.*.tmp`, `.MEMORY.md.*.tmp`, `.ideas-*.tmp`), plus any stale
   `.system-prompt-*.txt` a crashed run left. A symlink is unlinked, never followed, so nothing outside the data dir is touched,
6. seeds SOUL.md and MEMORY.md again from the shipped templates, so Max still starts.

What stays is deliberate: `settings.json` (provider, model, tailnet address, APNs ids) and the Mac's local
credential, so Max keeps running and the Mac app stays connected. So do the scheduler-wide hold
(`scheduler_state`), the attachment upload rate-limit rows (`attachment_admissions`), the local device's
row, and the logs outside the data dir (`~/Library/Logs/Max`). The phone is unpaired and returns to
pairing on its own.

The vault (`docs/vault.md`) is not part of the erase yet: it has no route and nothing writes to it today.
When its routes land, its `vault_entries` rows and the Keychain items behind them join this erase; deleting
only the rows would leave the owner's passwords in the Keychain with no way left to reach or remove them,
which is why the erase does not half-do it.

The answer is 200 with what was removed:

```json
{"erased": true, "removed_rows": 42, "removed_paths": 7, "unpaired_devices": 1, "failed_paths": []}
```

A path that could not be deleted (a Chrome profile held open, for instance) is named in `failed_paths`
instead of failing the whole erase after the rows are already gone; the apps show those names.

## Tests

The erase is destructive by design, so engine tests only ever point it at `Settings(data_dir=tmp_path)`.
`erase_max` takes the whole `Settings` and refuses a data dir without a store (`EraseStoreMissing`) instead
of creating one, so a mistyped path cannot erase or invent a directory. There is no CLI for the erase.
