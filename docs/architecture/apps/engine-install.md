# Max architecture: apps: engine install

Part of [Max architecture: apps](../apps.md).

## Mac packaging and permissions

- **Python lives outside the bundle**: a uv-managed runtime and the engine in `~/Library/Application Support/Max/`.
  The launcher finds it there. This avoids signing every PyObjC and Playwright library for library validation.
  Max.app ships engine source, its lockfile and initial memory templates, plus a pinned uv binary checked at
  build time. The build writes an engine build id into the bundled source (`src/maxd/build-id`): a SHA-256
  over the bundled engine source, `uv.lock` and `.python-version`. On first launch, or whenever the bundled
  build id differs from the installed `.max-version` receipt, it prepares a relocatable environment with
  pinned Python before stopping the old engine; the marketing version alone never decides. An install from
  before build ids holds its marketing version in that receipt, so it updates once. It atomically switches
  trees, keeps the previous engine until loopback health and the authenticated `GET /v1/version` report
  that build, and restores it if startup fails. Before it stops the running engine it runs
  `maxd --schema-version` in the prepared environment and reads the database's `PRAGMA user_version`
  through a read-only SQLite connection; an engine that knows fewer migrations than the database is refused
  (`Install refused: engine schema N is older than database schema M` in `engine-install.log`), the running
  engine is left alone, and later launches of the same app re-check that receipt without preparing again.
  Every `engine-install.log` line starts with a UTC ISO 8601 timestamp, including installer command output,
  and each install attempt ends with one `Install summary: from=<build|none> to=<build|none> ms=<elapsed> outcome=<ready|refused|rolled_back|awaiting_approval|failed>` line.
  Just before the switch it writes `.engine-install-verifying` in the data directory (the build and the
  database version with the old engine stopped, and the backup's name) and removes it once the health verdict
  is in. After a failed verdict, the installer stops MaxAgent and takes the data lease before recording
  that rollback has begun. The journal is flushed before the failed tree is renamed out of the start path
  (to `.engine-discard-<uuid>`, later collected during a successful rollback or installation),
  so no engine can start while the store moves: MaxAgent exits at every start until a tree is back. The database
  goes back from a backup at the recorded version and is verified: it must report that version, and its main
  file and `-wal` must still be byte for byte the backup's (`-shm` is an index a read-only read may rewrite, so
  it is not compared); the verdict is recorded in the marker; then the previous tree moves from `engine.old`
  into place, and the marker is removed last. Each step is judged from what is on disk and the progress the
  marker records (the replaced-database folder, written before the first file moves, and the verified restore),
  so a rollback cut off at any point is finished at the next launch before anything else and a restore never
  runs twice. A previous tree an older pass already put back is moved aside again before the database moves.
  A resumed rollback holds the same lease even when only the marker is left. A failed or unverified
  restore, or a marker that cannot be read, is shown to the owner and keeps the marker and the backup.
  Restarting Max resumes verification after an interrupted switch, and ignores a marker whose switch never
  happened.
  Before activation or rollback mutates the engine tree or database, the installer also takes the daemon's
  nonblocking `maxd.lock`. If another engine holds it, the operation reports busy instead of replacing files.
  The lease is released before starting the replacement engine.
  The installer can resume an older half-completed rollback when the failed build matches the journal and
  the previous tree is already in place. A previous-version backup named in a legacy tree receipt is read
  before use; a guessed filename is not enough. If the recorded pre-install store did not exist,
  the new database and sidecars are moved into `database-replaced-*` instead of being deleted. Completion
  of that step is recorded before the previous tree returns, even if there were no files to move. A
  later retry will not move the previous engine's new store. When an older app has already put its
  settled previous tree back, its live store is kept. A missing marker does not establish that the store
  was absent. If the correct store cannot be verified, recovery stops without deleting the data.

  [APFS atomic safe-save](https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/APFS_Guide/Features/Features.html)
  protects a single namespace operation; it does not document persistence ordering across unrelated
  renames after power loss. The installer uses [`F_FULLFSYNC`](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/fsync.2.html)
  for marker and backup bytes, for SQLite recovery files when copied or moved, and for their affected
  directories before proceeding to dependent steps. Flush failures stop the transition and are logged.
  macOS accepted the calls on files and directories on the tested APFS Data volume; that does not
  establish a universal drive guarantee, or substitute for a power-loss test.

  **Blocked recovery:** Max stops the engine when it cannot verify a safe restore. For recovery files
  that need repair, Open Recovery Folder shows the existing data directory; Open engine logs explains
  which step blocked. A transient launcher error uses the ordinary retry and log controls. Do not remove the journal or replace just one SQLite file to force
  startup. To preserve everything, quit Max, stop MaxAgent and any manually started maxd, confirm
  none is running, and copy the entire recovery directory to a private location. Keep that export.
  If recovery needs its missing backup, put the verified pre-update backup back under the exact
  name in `backups/`, together with the `-wal` and `-shm` files from that same set when present.
  Do not mix sidecars between copies. Leave the live files, engine trees and marker in place so Max
  can validate and resume. If an older install did not record a backup receipt, copying a file to a
  guessed name cannot repair this state; keep the export and contact support. A successful recovery
  with only journal cleanup left still reports success; a retained journal cannot repeat a verified move.
  If the exact set is unavailable, keep the export and ask for help rather
  than discarding recovery. Retry only after the reported condition is fixed.

  The installer does not rewrite user data or roll back database migrations, except as described under
  Operations. A symlinked development engine and the existing Login Items approval are never overwritten.

  **Prune rule:** after taking the install lock, the installer removes only installer-owned stale paths
  directly under its Application Support root. A real directory named `engine.broken-*` (not a symlink)
  is removed when its own modification date is older than 24 hours. The private `uv-cache` directory
  (not a symlink) is removed when its modification date is older than 30 days; each successful
  dependency sync refreshes that date, so a cache in regular use stays. Files, symlinks directly under
  the root, recent directories and all other paths are kept; a symlink inside a tombstone is unlinked
  as a link and never followed. Removed tree and byte counts are measured at these paths and logged as
  one timestamped `Prune:` line in `engine-install.log` when something changed; a prune failure is
  counted and never blocks an install. The root is validated once as the expected user-owned real
  directory and each entry is re-checked with `lstat` before `unlink`/`rmdir`; a stale tree is first
  renamed to a `.prune-*` tombstone. Root and tree enumeration is incremental under one monotonic
  clock and entry budget (including the root listing); each tombstone stops within 512 entries or
  50 ms per pass, resumes on the next pass, and a failure on one tombstone does not block others
  (`incomplete=1` is logged when the budget or a failure left work unfinished).

  **Bounded output drain:** installer output is read in turns of at most 64 KiB or 16 reads,
  whichever comes first; the drain checks cancellation and the install deadline before every
  read, so a command that keeps writing cannot hold the install loop. A pending log line is
  capped at 8 KiB; past that point the rest is dropped until the next newline and the line is
  written once with the fixed ` …[truncated]` marker. Only output bytes are truncated; no other
  data is logged.
