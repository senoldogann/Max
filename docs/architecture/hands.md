# Hands: shell, files and apps (planned)

Everything on this page is **planned** (task 316), except app opening (task 323), the shell tools (task
321, engine-side), the file tools (task 322), conversation taint for its current sources and memory writes
(task 319) and the `run_commands` category (task 320), which have landed. The shell does not read the stored taint yet: `main.py` still passes it an
always-tainted signal, and its commands still map to `system_settings` instead of `run_commands`; wiring both is
a follow-up.

Max must be able to do anything a person at the Mac can. Today it acts only through the desktop (accessibility)
and the browser. It cannot create a file, run a command or open an app that is not running. Hands add three MCP
tools. Each is a thin adapter over pure policy, and each goes through Max's own approval gate.

The tools are ported from the owner's earlier project Dot (github.com/senoldogann/Dot, commit f220a1e) and adapted
to Max's rules. The Claude Code CLI's own Bash, Read, Write and Edit stay off. The CLI child holds
`MAX_LOCAL_MCP_TOKEN`, so CLI Bash could call Max's MCP directly. CLI tools also bypass taint and the per-call
sandbox, and they would give hands to only one provider.

The design was reviewed by an independent red team on 2026-12-12. Every change below comes from that review.

## Taint (task 319)

A conversation is **tainted** once untrusted text has entered it.

- **Sources:**
  - every `browser_*` tool, Max's own `web_search` (task 351), `web_fetch` and `watch_video` (task 331);
  - `desktop_look` and `desktop_search` text, and `desktop_act`, whose result ends with a look at the app (task 628);
  - `calendar_events` and `reminders_list`, whose results may carry other people's words;
  - `shell_run`, `shell_poll` and `shell_kill` output, which can carry any file's text or a fetched page;
  - `mail_search` and `mail_read` (task 612; untrusted in `TOOL_TRUST` in `engine/src/maxd/agent/taint.py`
    and reported through the taint seam). A reply notice the Mail sweep posts into a chat is not a source:
    its text is fixed words, and the stranger's sender and subject live only on its `mail_reply` card
    (`UNTRUSTED_ITEM_TYPES`), which never reaches the model;
  - `messages_read` and `one_time_code` (task 611; they call the taint seam already);
  - a `memory_recall` excerpt from a conversation that is itself tainted;
  - `file_read` (task 322; a file's text may hold anyone's words, workspace files included) and
    `file_list` outside the Max workspace;
  - memory written while the conversation is tainted;
  - a signed hook's payload (task 345): `mark_hook_conversation_tainted` in `store/run_queue.py` sets the
    flag in the transaction that creates the hook run's chat, so the run starts tainted and a goal,
    progress-note or schedule write it makes asks on a Memory card. A hook run also stays Ask Risky
    whatever its schedule's mode (`HOOK_APPROVAL_MODE`), and rotating a Full Auto schedule's hook secret
    needs a device proof.
    Switching a schedule to Full Auto deletes its hook secret, so no secret armed without proof
    survives the switch; the owner re-arms it with a proof (review-511-r2). That keeps "a Full Auto
    hook needs proof" true in any order of steps, which matters once `HOOK_APPROVAL_MODE` follows
    the schedule.
- **Scope:** taint lives on the conversation, not the run, because the prompt replays the history every turn.
- **Effect:**
  - every shell command asks, allowlisted ones included, even in full_auto (lead decision on task 321, matching
    memory writes);
  - the shell's sandbox profile switches to `(deny network*)`, which also closes DNS exfiltration;
  - memory, goal and schedule writes ask, on a card showing the full text that will be stored.
  - steps classified as `system_settings` ask after taint, including accessing a known
    local network destination. A permission Block still refuses instead of asking.
  - every generic Mac input step asks before dispatch in every mode, even when the target's
    visible label cannot describe its effect; desktop observation still follows its normal policy.
    This covers app and menu actions, shortcuts, editing controls, and activity in a different
    app through the desktop, without guessing from keys, labels or app names. A decision made before
    taint cannot dispatch after taint. Existing explicit Blocks still refuse.
  - Mac approval cards remove invisible characters from display labels, show reviewable typed text
    with known secrets redacted, and require opening the card rather than allowing from a push
    summary. Overlong text is left to the owner. The native driver refuses protected startup
    documents and leaves app dialogs without a verified destination to the owner; it never
    treats a label as a path. Unrecognized custom surfaces still require a card; they do not
    imply that Max knows what an arbitrary control will do.
    Browser-owned interactions are still classified from the resolved control and the applicable
    policy. An approved site or page does not make every application-defined control observable;
    Max cannot infer all shortcut or custom application effects from a label. Use browser control
    restrictions or finish sensitive actions yourself. Card redaction recognizes known secrets,
    not arbitrary sensitive text the model has never registered.
  - removing a browser extension asks in a tainted conversation and names the exact extension
    identifier. Untainted extension removal follows its existing policy.
  - uploading a file the run did not download itself always asks, even in full_auto: the upload
    happens after the run read a web page, so the instruction may have come from the page, and a
    file that leaves the Mac cannot be taken back (task 327).
  - until taint lands, `mail_search`, `mail_read` and `mail_draft` ask in every mode, Full Auto
    included, whatever the chat read (review of task 612): a page could otherwise have Max search
    and read the owner's mail with no card and carry it out through the web tools. A Block on Mac
    control still refuses them. The rule is the asks-until-taint list
    (`engine/src/maxd/agent/taint.py`, `_ASK_UNTIL_TAINT`), read by `always_asks`.
  - `desktop_look`, `desktop_search` and `desktop_act` aimed at the Mail or Messages app ask too, in
    every mode, Full Auto included (review-522-r2): reading the screen there shows the same strangers'
    words a `mail_*` call gates, so "mail always asks" must hold through the desktop path as well. The
    rule is `_SCREEN_MAIL_BUNDLES` in `gate_categories.py`; a Block on Mac control still refuses them.
    "Always asks" covers Apple Mail (`com.apple.mail`) and Messages (`com.apple.mobilesms`) only:
    other mail apps, such as Outlook, do not ask under Full Auto (review-522-r3).

**Built.** `conversations.tainted` (the task 319 migration, 0 or 1) is the stored flag; it never clears. The migration
taints existing conversations whose stored tool calls name a source. Every registered tool is classified
trusted, untrusted or conditional in `maxd.agent.taint.TOOL_TRUST`; an unknown tool counts as untrusted, and a test walks
the registry `main.py` builds so a new tool cannot land unclassified. Max's own tools mark through a registry
wrapper before their handler runs, so an exception or an error result cannot skip the mark; when the mark
cannot be stored the handler does not run and the result is withheld. `memory_recall` marks conditionally,
when a hit comes from a tainted conversation. `web_search` is Max's own tool (task 351), so it marks through
the same wrapper as `web_fetch`, and its untrusted-content hook marks again before the results return; the
CLI's own web tools are denied. `generate_image` is trusted: its picture is the run's own. The run also
marks when a tainting call appears in the stream, a second mark that only covers timing. A run starts from the stored flag, and
`RunContext.taint` is a latch the gate and the tools read; when the flag cannot be read at run start the run
fails closed through the same path as any other failed run, so a scheduled run still counts toward its
failure streak and pushes. While the latch is set, `memory_append`, `memory_write`, `goal_create`,
`goal_update_progress` and `schedule_create` ask in every mode: an Allow or Full Auto cannot relax them
below Ask, and a Block still refuses; a tainted goal or schedule write carries the Memory category for that
check (a schedule write keeps its System settings category too), and a tainted write whose stored text does not fit the card whole (280 characters per field, one
line with single spaces, no hidden or control characters) is refused before the gate. The conversation routes carry
`tainted: bool`, defaulted in the schema to `false` so a newer app reading an older engine's response reads it as
absent and untainted; maxd always sends it.

Hidden means default-ignorable or blank-rendering, not only Unicode category C (`maxd.hidden_text`, one
rule for the card check and the prompt): variation selectors, Hangul fillers and the blank Braille pattern
are refused too, so a payload spelled in variation selectors after an emoji cannot reach MEMORY.md. That
also refuses an emoji written with U+FE0F while tainted, and a ZWJ emoji sequence with it; the cost is
accepted, and the refusal tells the model to write plain text. Two more emoji costs while tainted, also
accepted: a keycap emoji (1️⃣, which carries U+FE0F) and a subdivision flag (built from tag characters)
are refused, as is U+FE0E; country flags, skin tones and plain emoji pass. Whitespace is held to the same
rule (round 3): the card collapses every whitespace run to one space, so while tainted the stored text
must be exactly what the card shows -- one line, single spaces between words, nothing at either end -- and
a multi-line note or schedule prompt is refused, with the refusal telling the model to write one line
with single spaces; that cost is accepted too. A tainted whole-file `memory_write` holds each added line
to that rule by itself, checks removed lines by length only (they are never stored, so an indented, a
double-space or a U+FE0F line can be removed or replaced), and refuses new content with a whitespace-only
line the old content does not have or a line separator other than a newline (U+2028, U+2029, VT, FF,
FS, GS, RS, NEL, or a CR the old content does not already have on that line), because the card's diff
never shows those (round 4, `maxd.approvals.card_fit`). In a file with CRLF line ends that also refuses a
tainted edit that keeps the CR on a line it changes or adds; the same edit written with plain newlines
gets a card, and the refusal names the line break. The control stops outside text from storing what a
model reads directly and the card does not show. Channels that need a decoder agreed in advance are
accepted and not checked: how many empty lines a file has, where a whitespace-only line it already has
sits, a trailing newline, the choice between synonyms, the order of bullets. A conversation that is not
tainted keeps the rule memory had before taint: a SOUL.md change must fit the card with its added lines
compared whitespace-collapsed (hidden and control characters still refused) and its removed lines by
length; MEMORY.md, `memory_append`, goal and schedule writes are not checked. So the emoji costs above
apply to a SOUL.md addition that is not tainted too: ❤️ and a keycap (1️⃣) must be written without
U+FE0F, and a ZWJ sequence, a subdivision flag, a private-use character or an emoji newer than the
engine's Unicode version cannot be added to SOUL.md by the agent at all. Each `memory_write` refusal
names its reason; `memory_append`, goal and schedule refusals share one text that lists every rule. The
prompt copy strips more than it shows, so any rewrite from it, or from the copy a revision conflict
returns, drops characters from the file on disk without the owner seeing it: a MEMORY.md write that is
not tainted (no card unless Memory is set to Ask), a tainted one and a SOUL.md write (whose card shows
`I ❤️ tea` removed and `I ❤ tea` added, which look alike). The nightly tidy drops them too: it
rewrites from its own copy, which strips the hidden set. ❤️ becomes ❤, and from the prompt copy
private-use characters and emoji newer than the engine's Unicode version are lost. A replace and a tidy
each keep a backup of the file they replace. Every prompt read of SOUL.md and MEMORY.md strips the
hidden set -- the system prompt copy strips Unicode category C as well, except newline and tab -- so text
stored before this check, or written by hand, cannot carry it into a later chat either. A stored-text
approval (memory, goal and schedule writes, the SOUL.md write among them) has no Allow action on a
notification, whose body is only the summary: its notification category offers Open and Deny only, on the
Mac and in the push payload, and so does any title kind the app does not know; an older app that does not
know the new category shows the notification with no action buttons. Open lands on the approvals list, so
for those kinds the list row shows the card's detail rows in full before its Allow, on iOS and the Mac
(round 3); and the Mac re-checks the title kind a notification carries when Allow arrives, so a
notification an older app posted opens the app instead of allowing from the summary.

## The `run_commands` permission category (task 320)

The policy table gains a `run_commands` category, with the default "inherit". **Built** (the task 320 migration); no tool
resolves to it until the shell lands. Under taint it asks in every mode, Full Auto and an explicit Allow included
(`maxd.store.policy.gate_result`); Block still refuses.

- In ask_risky it asks (`_ASK_RISKY_ASKS`).
- Reads resolve to no category, so they never ask.
- The approvals category CHECK is rebuilt.
- The Swift `ApprovalCategory` gains the case. The API version stays 3: the stable app does not mis-act on the new category or title-key fields, so nothing old breaks; the open-response rows count from the next stable tag that carries them, and this PR lands after that tag.
- Deletes still use `delete`, and network sends use `send`.
- The agent's `schedule_create` moves here from its stand-in, System settings (task 326), and its
  always-ask narrows to tainted chats once task 319 lands.

## `shell_run`, `shell_poll`, `shell_kill` (task 321, landed engine-side)

Until task 320 lands the `run_commands` category, a command outside the allowlist interim-maps to `system_settings` in the gate and always asks, which is stricter than the design below, never looser; landing 320 replaces that mapping. Until task 319 lands taint's real signal, every run counts as tainted (review-424): every command asks in every mode, safe ones and Full Auto included, and the sandbox denies the network; the profile builder and the gate already take the flag, so landing 319 only changes what `main` passes. The spawn helper is `MaxShellHelper`, embedded at `Contents/Helpers/` in Max.app; MaxAgent points maxd at it with `MAX_SHELL_HELPER_PATH`, and without it the shell is unavailable.

**Spawn.** Commands run in `/bin/zsh -c` under `sandbox-exec`, started by a small C helper that calls
`responsibility_spawnattrs_setdisclaim`. Children therefore never inherit MaxAgent's Accessibility, Screen Recording,
Automation or folder grants. Without this, an injected `osascript -l JavaScript` could click Allow on Max's own
approval card. A `safe` command runs in `/bin/zsh -f -c` instead (no startup file but the root-owned
`/etc/zshenv`) with `PATH` pinned to `/usr/bin:/bin:/usr/sbin:/sbin`, so neither `~/.zshenv` nor a `~/bin/cat`
earlier on the owner's PATH stands in for the reader the classification allowed (task 589). An allowlisted
program found only outside those folders (`rg`, `fd`, `jq`, `tree` from Homebrew) then fails as not found;
called by its full path it is no longer a bare name and asks.

**Process.**
- stdin is /dev/null and stderr is merged into stdout.
- Each command gets a new session, and its whole process tree is killed on timeout, cancel or `shell_kill`, `setsid` children included; when a detached descendant cannot be verified dead, the result says so. A background job whose shell exited while a child still runs in its process group counts as running until the group is empty, so poll, the running cap, `shell_kill`, chat delete and shutdown all see it; a synchronous run kills such a child instead of leaving it untracked. A `setsid` or double-forked descendant that still holds stdout also keeps its job live (its output reader never sees EOF) and is reported as a detached descendant that may remain, but once it is orphaned it cannot be named from the process table, so the kill cannot reach it: `shell_kill` then stops reading it and finishes the job, reported, so it frees its running slot. Once a job's shell has been reaped its pid and pgid may be reused by unrelated processes, so a watcher latches the moment the job's group is empty and from then on nothing signals that pgid; after the reap the kill names only members of the job's still-live group, never the old shell's parentage; on macOS the timeout, cancel, `shell_kill`, chat delete and shutdown also sweep by responsible pid (task 589): the helper's disclaimed child (the anchor, read with its start time at spawn) is responsible for every descendant however it forks, so a double fork plus `setsid` that closed its stdio is still found, stopped and killed, read through `responsibility_get_pid_responsible_for_pid` and `proc_pidinfo`. The kernel names the anchor only while it lives (once it exits, each orphan names itself), so the sweep runs before the tree kill and holds the anchor stopped until everything it names is killed, then kills it last. Only processes started after the anchor are taken, and once a stranger holds the anchor's pid (another start time) only those started before it, so a reused pid names nobody new. A job whose shell exited before its anchor could be read, a stranger that took the anchor's pid and exited again before the sweep (a full pid wrap inside the job's life), and a descendant left behind once the job's shell (the anchor) has exited, after a clean synchronous exit or in a background job, stay outside the sweep — the sandbox, not the kill, is the boundary for those. Only the chat that started a background job may poll or kill it, from any later run of that chat; deleting the chat kills its jobs.
- A synchronous run lasts at most about 100 s, which fits inside the 720 s MCP tool timeout after a late approval.
  Longer work is a background job, followed with `shell_poll` and stopped with `shell_kill`.
- `live()` is re-checked just before the spawn.

**Output.** It keeps the head and the tail (64 KiB + 192 KiB) with an omitted marker. It is fenced as untrusted
data and masked against known secrets.

**Environment.** It is the login environment, filtered:
- every `MAX_*` variable is dropped by prefix;
- secret-looking names are dropped by Dot's name filter;
- fixed values are set: `TERM=dumb`, `PAGER=cat` and `GIT_TERMINAL_PROMPT=0`.

**Sandbox profile.** Its builder is pure. It denies:
- the Max data dir (by realpath), `/Applications/Max.app`, `~/Library/LaunchAgents` and `~/Library/Keychains`;
- the private key files in `~/.ssh`, its subdirectories and through symlinks (the agent socket stays open), plus `~/.aws`, `~/.netrc`, `~/.npmrc`, `~/.config/gh`, `~/.gnupg`, `~/.docker`, `~/.kube`, `~/.git-credentials`, `~/.config/op`, `~/.config/gcloud`, `~/.pypirc` and `~/.cargo/credentials.toml` (and the older `~/.cargo/credentials`, task 589), plus `~/.codex/auth.json`, `~/.vault-token`, `~/.pgpass`, `~/.config/github-copilot`, `~/.terraform.d/credentials.tfrc.json`, `~/.azure`, `~/.gem/credentials`, `~/.config/hub`, `~/.yarnrc.yml` and `~/.m2/settings.xml` (review-531-r1); sealed paths resolve symlinks before the check. Configstore, OpenCode auth, rclone, s3cmd and Wrangler are
  likewise sealed, including `~/Library/Preferences/.wrangler`. `docker` and `kubectl` therefore cannot read their configs from the shell. The sealed list is best-effort: shell histories and per-project `.env` files cannot be sealed outright;
- browser profiles and the Mail and Messages stores;
- Launch Services at the mach level (`launchservicesd`, `lsd.mapdb`), the pasteboard and launchd jobs;
- exec of `/usr/bin/security`.

**Classification.**
- Only a single simple command, with no `$ \ ; | & < >`, newline or glob, from a trimmed allowlist with per-command
  flag denylists, is `safe` (it runs without asking only in a clean chat, once taint lands). A long flag is denied
  by any prefix of a denied one, as `getopt_long` resolves abbreviations (`sort --out=v`, `file --comp m`); a
  command whose extra positional writes (`uniq`, `xxd`, `base64`) is safe with at most one, and `uniq`/`xxd` stop
  reading options at their first positional, so every later word — a dash word included — is the output file
  (`uniq in -x.zsh` writes `-x.zsh`, `xxd in -c` writes `-c`); `xxd` is read by each word's first letter as it
  parses them (`xxd -ps in out` writes `out`); and Spotlight's `mdls -plist` output option asks, including the
  long option and its prefixes before an optional `=FILE` (confirmed to write on macOS 26, task 630).
  `awk`, `less`, `more`
  and `printenv` are not on the list. The approval card shows the command exactly as written, newlines and tabs
  as visible markers, scrollable and never truncated, and the audit row stores it whole.
- Everything else is `run_commands`. A line carries the union of its segments' kinds, so `rm x; python3 evil.py` is `delete` and `run_commands` at once: one kind's Allow cannot wave another through, and a Block on any kind in the union blocks the line.
- The classifier keeps both raw and comment-stripped interpretations and retains labels from both ways of
  splitting adjacent group operators. Known zsh evaluation flags and executable glob qualifier forms need
  Delete and Send review in addition to command review. Unknown compound syntax still asks, but this
  classifier does not fully evaluate shell grammar (task 630).
- Delete patterns map to `delete` (destructive writes included: `truncate`, `sed -i`, `git reset --hard`, a redirect into a file), and network senders map to `send`.
- `osascript` always asks. `sudo` is refused by a raw word sweep over the whole line, so quoting cannot hide it and a line merely mentioning it is refused too; the owner runs it. An embedded line (`sh -c`, `env -S`, `script -c`, `eval`, `find -exec`, a git `!` alias with its trailing arguments, and every `$(...)` or backtick substitution, double-quoted ones included) is classified as a full line and unioned in; `safe` is whole-line only, so an aliased or nested `ls` still asks.

Dot's 5,230-line parser is not ported. The boundary is taint plus the sandbox, and the classification only labels
the approval card. A Delete or Send Block covers only the recognised patterns, and blocking System settings
blocks the whole shell.

## File tools (task 322)

**Built.** The file tools are `file_read`, `file_list`, `file_write`, `file_edit`, `file_trash` and `file_undo`
(`maxd.agent.tools.files`, over `maxd.files`). `file_undo` is the one tool the design did not name: the journal
needs a way back that the owner can ask for in chat. The six names are an exact set (`maxd.files.categories`), so
a future tool called `file_*` still meets the risk classifier.

**Paths.**
- Each path is resolved with realpath, then firmlinks, then a case-folded containment check.
- Every component is opened with `O_NOFOLLOW` through `dir_fd`, so a link added after approval is refused.
- Writes are atomic: a temp file beside the target, then `os.replace`.

**Roots.**
- Only the Max workspace is free: reads, lists, writes, edits and undos there never ask.
- `file_read` taints wherever the file is (`untrusted` in `TOOL_TRUST`): a file's text may hold anyone's words,
  workspace files included. Lists elsewhere are allowed and taint before the result returns. Edits and undos
  elsewhere taint too, before any result that depends on the file's text (a "not found" is a bit of it); the card's
  own read of the file goes to the owner only, so the gate decides on the run as it was. Those three are
  conditional in `TOOL_TRUST`; when the mark cannot be stored the result is withheld.
- Writes, edits and undos outside the workspace are `run_commands`. `file_trash` is `delete` everywhere, the
  workspace included. A tainted conversation asks for both, in every mode (`_TAINT_ASKS`).
- `~/.ssh` is never changed: no write, edit, undo or move to the Trash. Its `*.pub`, `known_hosts` and `config` may
  be read (and taint); every other name there is refused, since a private key can be named anything.
- A file with `st_nlink > 1` is refused wherever it is: Max cannot tell where its other names are, and one of them
  may sit in a refused root.

**Refused places**, before any card, for every tool. The list is kept in one place, `maxd.files.refused`, next to
the paths module; `file_roots` resolves each entry, and wherever a link in the data dir or LaunchAgents leads.
- Max itself: the data dir (and the development `engine` link, so the checkout); `~/Library/Application Support/Max`
  even when `MAX_DATA_DIR` points elsewhere, since MaxAgent always runs maxd from there; every `Max.app` bundle,
  by name wherever it sits (`/Applications`, `~/Applications`, a build folder) and the bundle whose MaxAgent
  started maxd (read from the parent's executable path, `maxd.files.bundle`).
- What runs inside maxd's process tree, found at startup and passed in by `main` (`ProtectedPaths`): the provider
  CLI binary, the file it resolves to and that file's folder; `~/.claude` (settings hooks, `CLAUDE.md`, agents,
  skills) and `~/.claude.json`, plus `CLAUDE_CONFIG_DIR` when set; `sys.prefix`, `sys.base_prefix` and the folder of
  the resolved interpreter; maxd's own package.
- Login items and secrets: `~/Library/LaunchAgents`, `~/Library/Keychains`, and every credential store the shell
  sandbox seals (`SEALED_HOME` in `maxd.files.refused`, imported by `maxd.shell.sandbox` — one shared list, so the
  file tools never refuse fewer places than the sandbox seals): `~/.config/gh`, `~/.aws`, `~/.netrc`, `~/.npmrc`,
  all of `~/.docker`, `~/.gnupg`, `~/.kube`, `~/.git-credentials`, `~/.config/gcloud`, `~/.azure`, `~/.codex/auth.json`
  and the rest of that list.
- Browser, mail and message data: the sandbox's sealed Library stores (`SEALED_LIBRARY`, same shared list — Chrome,
  Chromium, Firefox, Arc, BraveSoftware, Microsoft Edge, Vivaldi, Opera, Safari, and the Mail and Messages stores
  with their containers), plus Chrome Beta and Canary, Safari's app-support folder and `~/Library/Cookies`.
- System paths (`/System`, `/Library`, `/Applications`, `/usr/bin`, `/etc`, `/opt` and the like).
- Moving the home folder, the workspace or any folder that holds a refused root to the Trash is refused too.

**Taint per file** (`maxd.store.file_taint`, migration 23). When a tainted conversation writes or edits a workspace
file, the new file's device and inode are stored, with its path. A conversation that reads, lists, edits or undoes
a marked file is tainted in turn. An edit or an undo carries a mark forward to the file it writes; only a whole-file
write by an untainted conversation gives the file a new, unmarked inode, which clears it. Lookups go by inode alone,
since a volume's device number can change across restarts and a false match only taints more.

**The card** (`maxd.approvals.file_card`). The path is elided in the middle, so the file's name always shows however
deep a model pads it. A change outside the workspace shows what it writes: the text of a new file, or the added and
removed lines of a unified diff for an overwrite, an edit or an undo, each row capped at 280 characters with a
visible "[truncated]" and a `+N lines, -N lines` row for every kind. A tainted conversation is refused before any
card whose text would be cut, and told to make a smaller change, as a memory card-fit refusal works. A side larger
than 1 MiB is not compared; the card names both sizes and shows the new text.
The approval record (`target_json`) keeps the whole text or diff; events, logs and the summary carry lengths only.
The bytes the card was built from are hashed, and a file that changed after the owner was asked is not written.

**Never hangs on a TCC prompt** (`maxd.files.access`). Every disk call, resolving the path included, runs on the file
tools' own pool of four threads under a 10 s timeout, never the loop's default executor. A call that waits on a
privacy prompt, or that macOS refuses (`EPERM`), comes back as an error naming the grant (Desktop, Documents or
Downloads Folder, iCloud Drive, Removable Volumes or Full Disk Access) and the System Settings pane. Each call
carries a cancel flag (`maxd.files.guard`), set at the timeout and checked before every mutating step; the step that
changes the owner's file commits under the same lock. Once the timeout fires no write, move or undo takes effect,
and if one had already begun the error says it may still complete and to read the path before retrying.

**Delete and undo.**
- `file_trash` moves to the Trash (`trashItemAtURL`). There is no hard delete. The name is checked through held
  folders, and the move is given the path under `/.nofollow`, so a link swapped onto the path in between makes the
  move fail instead of being followed. The Finder's Put Back still works.
- Before an overwrite or an edit, the previous bytes go into the undo journal (`<data dir>/file-undo`, private files)
  with the SHA-256 of what Max wrote. When that fails, the file is not changed. `file_undo` puts back the newest copy
  of a path and drops it, so each call goes one change further back. It refuses when the file no longer holds what
  Max wrote (the owner or another app changed it since): the error says to read the file, then write it. There is no
  force flag. A new file has nothing to undo; trash it instead.
- Copies older than 24 h are pruned, and at most 200 copies and 256 MiB are kept, oldest first. Each copy writes its
  `.bin` first and its `.json` last; a `.bin` left without a `.json` for ten minutes is pruned, and a copy whose
  length is not its recorded size is not restored.

**Limits.** Reads stop at 2,000 lines, 2,000 characters per line and 60,000 characters in all (the result says which
offset to go on from), lists at 300 entries, and writes, edits and undos at 10 MiB. A binary file is named, not
read. A read's text is fenced as data (`file_content` with a nonce).

**Activity.** The tools map to `used_mac` in `activity/actions.py`, so the apps need no new words. A stored tool call
keeps the path and lengths only: `file_write`'s `content` and `file_edit`'s `old` and `new` are stored as
`<field>_length` (`maxd.files.arguments`).

## `app_open` and a reliable focus (task 323)

Landed as a `desktop_act` step, `{"action": "open", "app": …}`, not a separate tool. Like focus, it runs on its own,
never in a batch, and the owner's front app comes back after it.

**Arguments.** The `open` step takes an app identifier only, never a document or a URL, because
`open -a Mail file.eml` would be a path to sending.

**Resolve first.** The selector is a bundle ID or an app name; both resolve to one installed app bundle
before anything launches, because Launch Services resolves case-insensitively and by name, so the raw
string must not be what the refusals run on. A selector shaped like a bundle ID that no app has is tried
as a name (`draw.io`). A bundle ID resolves through
`NSWorkspace.URLsForApplicationsWithBundleIdentifier_` (every installed copy), a name through a scan of
the allowed folders with `fullPathForApplication_` for a localized name. The bundle's real
`CFBundleIdentifier` and type come from its Info.plist. Only regular apps (not background agents or
UI-element helpers) in `/Applications`, `/System/Applications`, `~/Applications` or the Cryptex app folder
(where macOS 26 keeps Safari; `/Applications/Safari.app` is a symlink into it) may open (Finder alone at
its exact `/System/Library/CoreServices/Finder.app` path). A bundle counts as where its path resolves to; a copy elsewhere (a DerivedData debug build, say) is refused with where it
was found, and a name matching several apps lists their bundle IDs. Every refusal — Max itself, the
password managers, the screen saver and the other system agents — and the permission gate run on the
resolved ID, case-folded, before the launch.

**Launch.** `/usr/bin/open -g <resolved path>`, in the background, with a retry on -600, then the checked
activation; the owner's front app is recorded before launching and given back on every failure after
the launch started. The running list comes from `lsappinfo`, because NSWorkspace goes stale without a
run loop. One `lsappinfo` call times out at about 5 s, one `open` at about 10 s, and a launched app
that disappears fails at a liveness check instead of the settle deadline. The waits poll on the single
desktop worker thread, never the event loop, and read the run's live check between polls: a Stop frees the
worker at the next poll (at most one `open` or `lsappinfo` call later), not after every attempt and settle
wait.

**Activate.** `AXFrontmost` plus `AXRaise` on the main window, verified by the frontmost pid; an app with no
on-screen window (Finder with none open) counts by `AXFrontmost` alone. If that fails, Max opens
the app's exact bundle path again through Launch Services, only while its pid is still running: an app
that quit meanwhile is never relaunched, and a restore never relaunches the owner's previous app.

**Focus.** `MacDriver.focus` uses the same path, because `activateWithOptions_` from MaxAgent is refused in most
tries on macOS 26 (task 314).

**Gate.** Opening an app is `desktop_control`, gated on the resolved bundle ID. Max's own apps are refused.

## Activity

Every call is one Activity row, with the command or path and its status. Command output and file contents never go
into Activity, only their lengths.
