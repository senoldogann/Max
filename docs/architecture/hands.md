# Hands: shell, files and apps (planned)

Everything on this page is **planned** (task 316), except app opening (task 323), the shell tools (task 321,
engine-side), the file tools (task 322), conversation taint for its current sources and memory writes (task 319),
the `run_commands` category (task 320), `apple_script` (task 324) and a tainted `web_fetch` asking as a send (task
358), which have landed. The shell uses the shared conversation taint and Run commands policy (task 687).

Every "asks in every mode", "always asks" or "even in full_auto" on this page has one exception: while
[Never ask](../never-ask.md) is on (task 830, the owner's decision), the ask runs as Allow with no card; a
Block still refuses, and the same action the owner denied earlier in the
run, under an unchanged policy, still refuses when checked again after
Never ask is turned on.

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
  - memory, goal and schedule writes ask, on a card showing the full text that will be stored;
  - `web_fetch` asks as a send, on a card showing the host first and the full address, query in full,
    because the called server reads the whole address and an injected instruction could carry data out
    in the query (task 358).
  - steps classified as `system_settings` ask after taint, including accessing a known
    local network destination. A permission Block still refuses instead of asking.
  - **Shipped:** generic Mac input asks in every mode; desktop observation follows its normal policy.
    App/menu actions, shortcuts, editing controls and other apps are included. Decisions made
    before taint cannot dispatch after taint, and explicit Blocks refuse.
    [Task 699 proposes effect floors](desktop.md#effect-floors-proposed) in `agent/tools/gate_categories.py`.
    The current gate and all other rules stay until a replacement is reviewed and implemented.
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
absent and untainted; maxd always sends it. While the latch is set, `web_fetch` asks in every mode too, classified
`send` beside `web_browsing` so a Block on either refuses it and an Allow on either cannot relax it below Ask
(task 358). The taint that counts predates the call -- the wrapper snapshots the latch before this call's own
mark -- so a clean conversation's first fetch stays passive and taints the conversation, and the next fetch asks.
Its card (`web_fetch_send`, a title kind the apps do not know yet, so they word it as the generic Send title)
shows the punycode host first and then the whole address, the query in full, continuing on further rows past 280
characters, with blank, control and hidden characters percent-encoded so the owner approves the address
the server reads; its notification offers Open and Deny only, since the summary names only the host.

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

## `desktop_act` in a tainted chat (task 371, design)

**Historical design, not the shipped rule or task 699.** See [Taint](#taint-task-319).
This proposal answers PR #312: that design makes writes of untrusted content ask the owner
even under Full Auto (memory, goals, schedules, SOUL.md, and every shell command), but `desktop_act` is not
on that list. In a tainted chat under Full Auto the agent can still type into any app, press keys and click,
reaching a terminal, a mail compose window, a chat app and System Settings. Typing page text into another
app is the same laundering path as a memory write, with wider reach, and today it needs no card.

**First, a trap in #312 as written.** `desktop_look`, `desktop_search` and `desktop_act` are untrusted in
`TOOL_TRUST`, and the wrapper marks the conversation before the handler runs. So a rule that simply asks
while tainted asks for every act after the first look, in every chat, because refs only come from a look, a
search or an act's own result view. That is not a taint rule; it abolishes Full Auto desktop work, including
the owner's own task in their own apps. The build therefore splits the mark by source. Taint records whether
untrusted content arrived through the desktop screen only (`desktop_look`, `desktop_search`, `desktop_act`,
`desktop_apps`) or through anything else (browser and Safari tools, web search and fetch, mail, messages, a
file outside the workspace, shell output, a hook payload, calendar and reminders). The memory, goal,
schedule and shell asks keep reading taint as #312 defines it, screen included: words on a screen can carry
an instruction into a memory write. Only the desktop rule below reads the narrower mark, call it outside
taint. Two screen cases count as outside taint, because the screen is showing someone else's words exactly
as the gated tools would: Mail and Messages, which already ask on screen in every mode
(`_SCREEN_MAIL_BUNDLES`), and a browser window, which is a web page read through the screen. The browser
bundles live beside `_SCREEN_MAIL_BUNDLES` as a screen-browser set (Safari, Chrome, Chromium, Arc, Firefox,
Edge, Brave); a look, search or act aimed at one marks outside taint, and a mutating act step aimed at one
asks in every chat, as Mail does, because typing into a browser's address bar through the desktop must not
be the way around the browser gate. The wrapper still marks before the handler runs, as desktop-source; the
handler upgrades the mark to outside taint once it has resolved the app bundle and before any screen text
returns, so no text enters unmarked and no step runs on a mark that should have been wider. The accepted
residual: instructions on screen in another app (a chat app, a shared document) can steer a click without a
card. That is the same trust Full Auto already places in the owner's apps, and an owner who does not want it
sets Mac control to Ask or Block, which applies in every chat.

**Recommendation: every mutating `desktop_act` step asks while the conversation holds outside taint, in
every mode, Full Auto and an Allow included.** A step is mutating when it changes state outside Max:
`click`, `double_click`, `right_click`, `drag`, `select`, `menu`, `type`, `set_value`, `press`, `key_combo`
and `open`. The observe steps do not ask for taint: `scroll`, `hover`, `wait`, `expect_text` and `focus`.
They are not state-free (a scroll can mark chat content read, a hover can open a preview, focus can trigger
on-focus behaviour); they are accepted because none of them commits anything, and in Mail, Messages or a
browser they ask anyway under the screen rules, which are tool-and-app rules and cover observe steps too.
The narrower alternatives were considered and rejected:

- *Only text and key steps ask.* A click is the commit in most apps: Send, Delete, Allow, a checkbox that
  turns a setting on, a dialog's OK. The classifier already names some of those (send, delete, payment,
  system settings, unknown), but a harmless label is a guess about one control, and under Full Auto with
  Inherit even a classified risk runs without a card. A page that can choose the click does not need the
  keyboard.
- *Only steps aimed at named apps ask* (terminals, mail, messengers, System Settings). The list is brittle:
  any app with a text field and a commit button is a laundering path (a notes app that syncs, a chat app
  nobody listed). The step kind is the stable boundary, the same reason every shell command asks while
  tainted, safe ones included, instead of a list of dangerous programs. The screen-browser set above is not
  this list: it names where outside words enter, not where steps may land.

**The card.** One card per step, as today: `risky_batch` already forces a step the owner would be asked
about to be sent alone, so the owner approves exactly that step and no batch card is needed; the build makes
`risky_batch` consult the same taint floor, or a tainted mutating step could stay batched. Today's card is
not enough to judge the step, so these are required additions, not descriptions of it: the app's name beside
its bundle ID (today only open and focus show a name), the action, the control's role and label, a drag's
source and destination and a right click's menu item, the full menu path, the selected option, and the key,
none of them truncated; a label, path or option that cannot be shown whole refuses the step before the gate
rather than asking on a cut text. The card also states the reason, in the owner's language: this chat has
read outside content, so Mac control asks. For `type` and `set_value` it shows the full text to be entered,
unmasked, with newlines and tabs as visible markers, chunked and scrollable like the shell card's command.
Today typed text is masked to a character count (`approvals/presentation.py`, `_typed_text`), which is right
when the owner asked for the typing; it is wrong here, because the text itself is what may have come from
the page, and the owner cannot judge a count. The exception is narrow: the text shows only when outside
taint is why the step asks, it lives on the card only (the stored presentation, Activity and the audit row
keep the length, never the text, including after the decision), secure fields are still never typed into,
and if redaction would hide part of the text the step is refused, because the owner cannot approve a text
they cannot read whole. One gap stays and is accepted plainly: a commit step acts on state that was already
there (the draft a Send click sends, the command Return runs in a terminal, a checkbox's current state).
Where the snapshot holds that state (a field's value, a checkbox's state) the card shows it; where it does
not, the card approves the step in that app on that control, not the unseen draft, and the reason line is
what tells the owner to look before approving.

**Meeting the existing gate.** The rule is a floor, like `asks_when_tainted` for the memory, goal and
schedule writes: it only adds asks, so nothing asks less than on main. An explicit Ask on Mac control or on
the step's risk category already asks, and then there is still one card, carrying the union of the
applicable categories (`desktop_control` plus send, delete, payment or system settings where the classifier
finds one), with the most specific as primary; today the card carries the primary only, so carrying the
union is part of the build. An Allow, Inherit and Full Auto cannot relax the taint ask below Ask. A Block on
Mac control, or on an applicable risk category, refuses without a card, as today. The refused apps are
unchanged and still refuse before the gate: Max itself, the password managers and the system agents. The
Mail and Messages screen rule is unchanged and still asks in a clean chat; outside taint adds the other
apps, it does not narrow that rule. Implementation is one predicate beside `always_asks` (the tool is
`desktop_act`, the step is mutating, the conversation holds outside taint), read in the same policy snapshot
as every other gate input, plus the source split in the taint mark and the card additions above. The
predicate matches on the target's action names, where a `key_combo` already arrives as `press`
(`gate_target`). The gate checks each step of a batch in order before any step runs; if outside taint
arrives from another run of the same conversation while a card is pending, the step is rechecked before it
is dispatched and asks again if the floor now applies. A look taints, as #312 decided: reading another app's
window is untrusted content entering the chat, and an act's result view does the same. The look itself does
not ask for taint (the screen rules excepted): reading is the taint event, and asking before every look
would tax the read that tells the owner what is on the screen. The residual is accepted: a page can steer a
look at a sensitive app and the text enters the chat, and from there it could still leave through the
browser tools under their own gate, which is a browser-egress question this section does not settle. What
the page cannot do is carry that text into another app, or act on one, without a card.

**The cases.**

- *A browser-only chat.* Reading a page is outside taint, so a desktop step later in that chat asks even
  though the owner never asked for desktop work there. That is the point: the page is the one actor who
  might want the step. The card's reason line says why, and a new chat is clean.
- *A mail-read chat.* `mail_read` is outside taint, and Mail and Messages on screen already ask in every
  mode. What the rule adds is every other app: the mail's text cannot be typed into a chat app, a terminal
  or a settings pane without the owner seeing the step and the text.
- *The owner gave a desktop task before the taint.* Steps that ran while the chat held no outside taint are
  not revisited, and there is no grandfathering after it: taint lives on the conversation because the
  history replays every turn, so the page text is still in the prompt beside the owner's instruction. From
  the outside taint on, mutating steps ask, including in later runs of the same chat. The owner's way back
  to Full Auto desktop work is a new chat, which is also the honest signal that the page is out of the
  prompt. A chat that only ever looked at the owner's apps never crosses this line: screen taint alone keeps
  Full Auto desktop work card-free, while still making memory and shell writes ask.

**Cost.** Cards equal mutating steps, and batching is lost for those steps while outside-tainted, because
each must be sent alone. Worked examples, Full Auto throughout:

- Fill a form in an app from a web page: open the app, type four fields, select one option, click Submit:
  seven cards. Scrolling to each field and hovering ask nothing. The same form filled from the owner's own
  instruction in a chat that has only looked at the screen is zero cards, so the outside taint costs seven.
- Copy a number from a PDF into a spreadsheet: focus the spreadsheet (no card), click the cell, type the
  number, press Return: three cards; with `set_value` instead of type and Return, two. Reading the PDF with
  `web_fetch` or `file_read` outside the workspace is what makes it ask.
- Rename a file in Finder after reading mail: click the file, press Return, type the name, press Return:
  four cards.

That is a real tax, the same one the shell already pays (every command asks), accepted for the first build
because the alternatives are worse: a per-app list leaks, and a batch card approves steps whose refs and
labels the owner cannot check one by one. If Activity shows the card count hurting, the follow-up is a batch
card listing every mutating step with its full text, bound to those resolved targets, decided on that data.

**Tests the build must add.**

- The source split: a clean look, search, act and `desktop_apps` mark screen taint only, and a mutating step
  after them does not ask; a browser, mail, messages, web, shell or outside-file read marks outside taint,
  and the next mutating step asks, in the same run and in a later run of the conversation; a new
  conversation does not ask.
- A look, search or mutating act aimed at Mail, Messages or a screen-browser bundle marks outside taint and
  asks in a clean chat; the upgrade happens before screen text returns.
- The pure predicate over every action: mutating actions ask under outside taint, observe actions do not,
  and nothing changes without it. Full Auto with Inherit, and an Allow on Mac control, still ask; a Block on
  Mac control and a Block on the step's risk category refuse with no card; a refused app still refuses.
- One card when outside taint and an explicit Ask both apply, carrying both categories.
- The card shows the app name and bundle ID, the action, the control's role and label, the full menu path or
  option, and the full typed text with visible newlines; a clean chat's card keeps typed text masked; the
  stored presentation, Activity and the audit row hold the length, never the text; a label, path, option or
  text that cannot be shown whole, or that redaction would partly hide, is refused before the gate with
  nothing typed.
- A multi-step batch holding a mutating step under outside taint is refused as a risky batch, and an
  observe-only batch runs whole; outside taint arriving while a card is pending makes the step ask again
  before dispatch.

## The `run_commands` permission category (task 320)

The policy table has a `run_commands` category, with the default "inherit". All three shell tools use it.
Under taint it asks in every mode, Full Auto and an explicit Allow included
(`maxd.store.policy.gate_result`); Block still refuses before any approval opens.

- In an untainted context, Inherit asks in Ask Risky and permits in Full Auto.
- Recognized deletes and sends also carry `delete` and `send` respectively.
- Blocking Run commands covers the whole shell, including inspecting or stopping jobs through the tool.
  It does not remove the owner's stop and cleanup controls.
- The API version stays 3.
- Moving `schedule_create` from System settings is separate work.

## `shell_run`, `shell_poll`, `shell_kill` (task 321, landed engine-side)

The registry classifies all three shell tools as untrusted and persists the conversation taint before
dispatch. The same latch drives the approval gate and sandbox: the served shell asks in every mode unless
blocked and has no network access. The spawn helper is `MaxShellHelper`, embedded at `Contents/Helpers/`
in Max.app; MaxAgent points maxd at it with `MAX_SHELL_HELPER_PATH`, and without it the shell is unavailable.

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
- Only allowlisted commands joined by nothing but `|`, `;` and `&` (no `$ \ < >`, newline or glob anywhere), each
  from a trimmed allowlist with per-command flag denylists, are `safe` (task 719: `ps -Ao pcpu,comm -r | head` reads
  only). The system checks `ps`, `top`, `sysctl`, `memory_pressure`, `pmset` and `diskutil` are safe only in their
  read forms: no `ps` environment flags (`e`, `E`), `top` with `-l` 1 to 10, `sysctl` with no `-w`, `-f` or
  `name=value`, `memory_pressure` with nothing but `-Q`, `pmset -g`, `diskutil list` and `diskutil info`. A safe
  line still uses Run commands, but with the restricted startup and PATH above. A long flag is denied by any prefix
  of a denied one, as `getopt_long` resolves abbreviations (`sort --out=v`, `file --comp m`); a command whose extra positional writes (`uniq`, `xxd`, `base64`) is safe with at most one, and `uniq`/`xxd` stop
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
the approval card. A Delete or Send Block covers only the recognised patterns, and blocking Run commands
blocks the whole shell.

## Interactive terminal (task 614, transport only)

The engine has a dormant PTY transport, with non-inheritable descriptors, nonblocking master I/O and a
16 KiB limit per operation. It retains no buffer, starts no child, and has no API or agent tool. A private
session binds it to one live run and stops new I/O before one shared cleanup task; a caller cancelling
its wait does not cancel cleanup. The transport closes after stop so a hangup cannot preempt the
helper's wait for its child.

The bundled MaxShellHelper has an opt-in controlling-terminal mode for a new session with terminal stdio;
it refuses to run without the fixed sandbox executable and keeps the existing responsibility-disclaimed
spawn path. An unregistered fixture exercises the gate and this host path with only the fixed local
echo program. It persists taint before requesting Run commands approval, rechecks approval at launch
and uses the no-network sandbox. After a controlled stop the helper must reap its child; escalation to
killing the helper alone reports unverified child cleanup. General command launch and model-facing I/O
remain out of scope until device-side isolation, output masking, and whole-session cleanup are proven.

A separate unregistered output adapter converts terminal bytes to inert text. It drops terminal control
sequences across reads, masks supplied known secrets before clipping the head/tail window, then uses the
existing untrusted-output fence. It does not expose a live terminal or identify unknown secrets.

**Readiness proof, not a launch contract.** The Mac test fixture exercises Apple's
[`POSIX_SPAWN_START_SUSPENDED`](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man3/posix_spawnattr_getflags.3.html)
with one bundled marker program: the parent observes a real stop, then only its private release pipe
may continue its unreaped child; EOF, malformed input or deadline instead kills and reaps it. This
tests a platform primitive, not TCC, sandbox isolation, or authority against another local process
that can signal the child. No production helper path uses this protocol. The unregistered release
controller checks the original run, both process birth identities, parent/session and responsibility,
the stopped state, stored taint, and a matching current Run commands grant again after the approval
wait. Replays, changed state, expiration or cancellation do not send a release. The native adapter
still owes trusted observations, a private endpoint inaccessible through terminal bytes, and isolated
whole-tree stop proof before any registration.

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

## `apple_script` (task 324, landed)

One tool runs AppleScript or JavaScript for Automation through `/usr/bin/osascript`, ported from Dot
(github.com/senoldogann/Dot at f220a1e, `src/dotagent/tools/apple.py` and `src/dotagent/desktop/script.py`) and
adapted to Max's gate. The prompt prefers it for Notes, Reminders, Mail, Music, Finder and System Events;
Calendar stays on EventKit (`calendar_events`), which reads without driving the app.

- **Gate.** A script is arbitrary code that can also send and delete, so the call falls under `run_commands`
  (primary), `send` and `delete` together: a Block on any of them refuses it with no card, an explicit Ask
  on any asks, it asks in Ask Risky, and while the conversation is tainted it asks in every mode, Full Auto
  and an explicit Allow on `run_commands` included (`gate_result`, task 320). A clean Full Auto chat runs
  it without a card; there is no always-ask. The approval card shows the language and the whole script,
  visibly exact and chunked like a shell command, names Send and Delete as also governing it, and the audit
  row stores it whole; the script is capped at 4,000 characters so the card always fits it. Sending mail
  through a script is governed by the Send category and that card; `mail_draft` stays draft-only.
- **Taint.** The result is another app's text, so it taints the conversation. The tool is `conditional` in
  `TOOL_TRUST` and marks after the gate allows and before osascript starts, so the gate reads the taint the
  conversation already had rather than this call's own mark, and no result enters unmarked; if the mark
  cannot be stored the script does not run.
- **Run.** osascript is exec'd directly, never through a shell, the script as one `-e` argument, in its own
  session, and every exit — clean, timeout (30 s, synchronous, covering the output drain and the process
  wait together) or a stopped run — promptly SIGKILLs the whole group (pgid = the session leader's pid):
  a backgrounded `do shell script` grandchild is not the owner's to keep, since the call is synchronous
  and nothing tracks it. It is not sandboxed and not disclaimed like the shell: driving other
  apps is the point, so it holds MaxAgent's grants. Its environment is the shell tools' filtered one
  (`MAX_*` and secret-looking variables dropped), but that is hygiene, not a boundary: an unsandboxed
  script runs as the owner and can read the disk or other processes' arguments, so the escape is plain —
  an approved script can reach anything the owner can, and the gate and card are the boundary. The prompt
  routes shell work to `shell_run`, never `do shell script` inside a script. The result text
  is fenced as untrusted data and capped at 16 KB; output past the cap is drained and dropped, never held.
  A timed-out script may still finish in its app, and the result says to check before resending.
- **Automation (TCC).** macOS grants Automation per target app, to MaxAgent as the responsible process.
  The first script that drives each app (Notes, Reminders, Mail, Music, Finder, System Events, ...) raises
  macOS's Automation prompt for that app, which only the owner at the Mac can answer; until then the call
  fails with error -1743 and the result names System Settings > Privacy & Security > Automation. A script
  that waits on an unanswered prompt times out at 30 s. Grants are per app, so allowing Notes says nothing
  about Mail: the owner approves each app once, the first time Max scripts it.

## Activity

Every call is one Activity row, with the command or path and its status. Command output and file contents never go
into Activity, only their lengths.
