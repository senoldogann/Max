# Hands: shell, files and apps (planned)

Everything on this page is **planned** (tasks 316, 321 and 323), except conversation taint for its current sources
and memory writes (task 319), the `run_commands` category (task 320) and the file tools (task 322).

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
  - every `browser_*` tool, `web_search` and `web_fetch`;
  - `desktop_look` text, and the same view `desktop_act` returns after its steps;
  - `calendar_events` and `reminders_list`, whose results may carry other people's words;
  - a `memory_recall` excerpt from a conversation that is itself tainted;
  - `file_read` and `file_list` outside the Max workspace (task 322);
  - memory written while the conversation is tainted (**planned**).
- **Scope:** taint lives on the conversation, not the run, because the prompt replays the history every turn.
- **Effect:**
  - every shell command outside the allowlist asks, even in full_auto (**planned**, with the shell);
  - the shell's sandbox profile switches to `(deny network*)`, which also closes DNS exfiltration (**planned**);
  - memory, goal and schedule writes ask, on a card showing the full text that will be stored.

**Built.** `conversations.tainted` (migration 21, 0 or 1) is the stored flag; it never clears. The migration
taints existing conversations whose stored tool calls name a source. Every registered tool is classified
trusted, untrusted or conditional in `maxd.agent.taint.TOOL_TRUST`; an unknown tool counts as untrusted, and a test walks
the registry `main.py` builds so a new tool cannot land unclassified. Max's own tools mark through a registry
wrapper before their handler runs, so an exception or an error result cannot skip the mark; when the mark
cannot be stored the handler does not run and the result is withheld. `memory_recall` marks conditionally,
when a hit comes from a tainted conversation. The CLI's `web_search` never reaches Max's tools, so the run
marks when the call appears in the stream. That marking is a timing property, not a guarantee: the CLI runs
the search itself, so Max cannot promise the mark lands before the results reach the model's next step, only
that it marks as soon as the call appears in the stream it reads. A run starts from the stored flag, and
`RunContext.taint` is a latch the gate and the tools read; when the flag cannot be read at run start the run
fails closed through the same path as any other failed run, so a scheduled run still counts toward its
failure streak and pushes. While the latch is set, `memory_append`, `memory_write`, `goal_create`,
`goal_update_progress` and `schedule_create` ask in every mode: an Allow or Full Auto cannot relax them
below Ask, and a Block still refuses; a tainted goal or schedule write carries the Memory category for that
check, and a tainted write whose stored text does not fit the card whole (280 characters per field, one
line with single spaces, no hidden or control characters) is refused before the gate. The conversation routes carry `tainted: bool`.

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

The policy table gains a `run_commands` category, with the default "inherit". **Built** (migration 22); no tool
resolves to it until the shell lands. Under taint it asks in every mode, Full Auto and an explicit Allow included
(`maxd.store.policy.gate_result`); Block still refuses. `delete` does the same under taint (task 322).

- In ask_risky it asks (`_ASK_RISKY_ASKS`).
- Reads resolve to no category, so they never ask.
- The approvals category CHECK is rebuilt.
- The Swift `ApprovalCategory` gains the case; older apps show it as unknown with Deny only.
- Deletes still use `delete`, and network sends use `send`.

## `shell_run`, `shell_poll`, `shell_kill` (task 321)

**Spawn.** Commands run in `/bin/zsh -c` under `sandbox-exec`, started by a small C helper that calls
`responsibility_spawnattrs_setdisclaim`. Children therefore never inherit MaxAgent's Accessibility, Screen Recording,
Automation or folder grants. Without this, an injected `osascript -l JavaScript` could click Allow on Max's own
approval card.

**Process.**
- stdin is /dev/null and stderr is merged into stdout.
- Each command gets a new session, and the whole process group is killed on timeout or cancel.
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
- the private key files in `~/.ssh` (the agent socket stays open);
- browser profiles and the Mail and Messages stores;
- Launch Services at the mach level (`launchservicesd`, `lsd.mapdb`), the pasteboard and launchd jobs;
- exec of `/usr/bin/security`.

**Classification.**
- Only a single simple command, with no `$ \ ; | & < >` or newline, from a trimmed allowlist with per-command flag
  denylists, runs without asking. `awk`, `less`, `more` and `printenv` are not on the list.
- Everything else is `run_commands`.
- Delete patterns map to `delete`, and network senders map to `send`.
- `osascript` always asks. `sudo` is refused; the owner runs it.

Dot's 5,230-line parser is not ported. The boundary is taint plus the sandbox, and the classification only labels
the approval card.

## File tools (task 322)

**Built.** The file tools are `file_read`, `file_list`, `file_write`, `file_edit`, `file_trash` and `file_undo`
(`maxd.agent.tools.files`, over `maxd.files`). `file_undo` is the one tool the design did not name: the journal
needs a way back that the owner can ask for in chat. The six names are an exact set (`maxd.files.categories`), so
a future tool called `file_*` still meets the risk classifier.

**Workspace.** The Max workspace is `~/Max`, made on the first write. It is not in the data dir, which is always
refused (and which the shell's sandbox denies), and not in Desktop, Documents or Downloads, which need a folder
grant MaxAgent does not hold. A relative path is in the workspace; only `~` and `~/` expand, to the owner's home.

**Paths** (`maxd.files.paths`, ported from Dot; the shell can reuse it).
- Each path is resolved with realpath, then named as the kernel names it (`F_GETPATH`, which joins firmlinks), then
  compared case-folded. A file named by number (`/.vol/…`) is refused.
- Every component is opened with `O_NOFOLLOW` through `dir_fd` (`maxd.files.held`), so a link added after approval
  is refused. A file is read only when it is a regular file, never a pipe or a device.
- Writes are atomic: a temp file beside the target, then `os.replace`. A replaced file keeps its permission bits.
- A path's words never reach the page-and-control classifier, so a file called "Pay now.txt" is not a payment. The
  category comes from the action the path's class sets (`maxd.files.categories`).

**Roots.**
- Only the Max workspace is free: reads, lists, writes, edits and undos there never ask.
- Reads and lists elsewhere are allowed and taint the conversation before the result returns. Edits and undos
  elsewhere taint too, before any result that depends on the file's text (a "not found" is a bit of it); the card's
  own read of the file goes to the owner only, so the gate decides on the run as it was. All four are conditional in
  `TOOL_TRUST`; when the mark cannot be stored the result is withheld.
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
- Login items and secrets: `~/Library/LaunchAgents`, `~/Library/Keychains`, `~/.config/gh`, `~/.aws`, `~/.netrc`,
  `~/.npmrc`, `~/.docker/config.json`, `~/.gnupg`, `~/.kube`.
- Browser, mail and message data: the Chrome (and Chrome Beta and Canary), Chromium, Firefox, Arc, BraveSoftware,
  Microsoft Edge and Safari folders under `~/Library/Application Support`, `~/Library/Safari`,
  `~/Library/Containers/com.apple.Safari`, `~/Library/Cookies`, `~/Library/Messages`, `~/Library/Mail`.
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
visible "[truncated]". A side larger than 1 MiB is not compared; the card names both sizes and shows the new text.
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

**Arguments.** `app_open(app)` takes an app identifier only, never a document or a URL, because
`open -a Mail file.eml` would be a path to sending.

**Launch.** `/usr/bin/open -b <bundle>`, with a retry on -600.

**Activate.** `AXFrontmost` plus `AXRaise` on the main window, verified by the frontmost pid. If that fails, Max opens
the app again through Launch Services.

**Focus.** `MacDriver.focus` uses the same path, because `activateWithOptions_` from MaxAgent is refused in most
tries on macOS 26 (task 314).

**Gate.** Opening an app is `desktop_control`. Max's own apps are refused.

## Activity

Every call is one Activity row, with the command or path and its status. Command output and file contents never go
into Activity, only their lengths.
