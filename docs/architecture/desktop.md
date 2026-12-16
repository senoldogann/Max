# Max architecture: desktop

- **Desktop:** accessibility snapshot with stable refs, every look capped at 8,500 characters
  (fence and its note included, Max's marker line outside the untrusted fence),
  `desktop_act` with up to 25 steps, accessibility press before pointer clicks. A locked screen or sleeping display
  fails desktop runs fast with that reason; browser-only runs continue. A dense window (one whose fitted
  full view would omit lines) returns a skeleton of its regions with counts, plus every focused,
  interactive or text node no region covers; `desktop_look` with
  `expand` set to a region ref reads inside that region from the same snapshot (refused once the
  snapshot is over 30 seconds old, or after an act), and a region that is itself
  dense returns its own skeleton. A repeat look at the same window within a run returns a marked diff of the
  changed lines when that is clearly smaller than the whole view: a changed line prints its whole
  context — its enclosing row, else the item below the nearest list, table, outline, grid or browser,
  else the outermost group below the window, else the enclosing cell or column, else the whole view;
  a candidate context widens a level at a time, to the whole view at the top, while it or any of its
  ancestors below the outermost enclosing container (below the window when there is none) has a sibling
  in the built view that acts beside data: an interactive role, or a node holding controls (an
  interactive role or any element that supports `AXPress`, itself included) and no data (a toolbar, an
  "Actions" group, a cell of buttons, a pressable "Delete" cell; data is static text, a non-control's
  value or a typed value, never a group's or control's own label). A sibling holding both data and
  controls is taken for another item and does not count, nor does a pressable node that is not an
  interactive role and holds data (an item, a row, a text, a group holding its text), nor a sibling
  row, whatever it holds; and when exactly one toolbar or tab group, counted together, sits directly
  in the window after pruning (a bar nested deeper is not counted), that bar does not count either.
  So a Delete
  that pruned item grouping (unlabelled groups emit no line) leaves bare or in a wrapper of controls only
  beside the changed data, even a level or two above it, is printed, unless that wrapper is the window's
  only bar or the Delete is a pressable part that shows text, and a table whose
  cells are its direct children prints whole when a cell of buttons sits beside the changed cell. When
  nothing encloses the changed line the context is the whole view, except for a focused text-entry
  control (text field, text area, combo box, search field), the typing case: with no other text-entry
  sibling it prints alone (a chat composer beside Send); among other fields it prints with the acting
  siblings between it and its neighbouring fields (a pruned to-do item's Delete, a form's Submit after
  the last field). A focused checkbox or button gets no exception. Change detection compares values
  before rendering clips them. Refs actually printed are issued. An unprinted ref stays issued only
  if its element is still present and either outside all containers in both reads, or in the same
  unchanged list, table, outline, grid, browser or scroll area. This uses the raw accessibility tree:
  a pruned scroll area still owns its hover toolbar, and changes in nested areas also dirty their
  enclosing areas. An outer area's own change also withdraws omitted refs in its nested areas;
  a change propagated up from one nested area does not withdraw refs in its unchanged siblings.
  Text values over 4,000 characters are counted for display but fingerprinted privately for scope
  comparison. Secure field and protected dialog values are excluded. The bounded view walk does not
  descend beyond 40 levels. A scope with unseen descendants at that cutoff is incomplete and cannot
  carry refs. A diff never crosses runs or windows. An issued ref acts only for the run it was issued
  to: another run naming it is refused like a stale ref, until it looks itself (task 353).

  Acting on a withdrawn ref returns “Look again.” The next look at that window shows a fresh full
  view or skeleton once, even if the screen keeps changing. An unchanged repeat look also refreshes
  when it would withdraw refs itself or refs withdrawn by a prior look remain. Otherwise changing
  views still get short diffs, and the marker gives the new withdrawal count when there is room.
  Expansion issues only what it prints. A control
  outside the outermost container, such as a true window toolbar button, can still act on the
  window or its selection; the marker says the selection is not shown.
  The presentation rules are pure functions in
  `desktop/view/look.py`, the diff context rule in `desktop/view/context.py`. `desktop_search(app, query)`
  (task 354) takes the same capture path as a look and searches the full captured view, never the
  skeleton-pruned one, so an element a skeleton left out is found in one call instead of expanding
  regions: matching lines (role, label and value contain every query word, case- and accent-folded)
  with their refs and nearest named ancestor, at most 20 shown, the marker outside the fence naming
  the total when more matched. Only the shown refs are issued, for the searching run; a search leaves
  no diff base and nothing expandable, so the next look presents the window whole. A blank query is
  refused at the tool boundary, and a secure field's value is never matched on or printed.

  **Additional gestures:** double click, right click, hover, modifier click and value replacement
  use a ref from the current run's focused window. A drag needs two refs from that same view;
  each endpoint is revalidated and both controls' policy categories apply. No step accepts raw
  screen coordinates. A right-click option must be a unique, enabled item with the exact title
  in a newly opened menu attached to that control. If the app does not expose that menu, the
  choice is refused. Focused value replacement reads back the value before reporting success.
  An explicit wait is capped at two seconds per step and six seconds per batch. An `expect_text`
  step after an action checks for newly visible exact normalized text in the same window, without
  searching secure fields. These gestures do not take the background paths below: they are
  pid-targeted events (value replacement an accessibility write), with the target brought forward
  first while Max is frontmost, and the result's note says `Path: pid` or `Path: ax`.
  `desktop_apps` lists limited running app names and bundle IDs through Desktop Control, without
  starting an app, returning paths, or listing protected apps.

  The accessibility adapter exposes `desktop_look`, `desktop_search` and `desktop_act` through the local tools endpoint. It reads a
  running app's focused window. It only acts on refs from the latest view. Accessibility actions come first; a step
  that needs events then takes one of three paths, chosen per step and named in the batch result's `Path:` note
  (task 609): through cua-driver in the background when the pinned, Cua AI-signed driver is installed
  (`MAX_DESKTOP_BACKGROUND_DRIVER=off` disables it, `MAX_DESKTOP_CUA_DRIVER_PATH` moves it), taking neither the
  owner's pointer nor focus and never bringing the target forward; on the owner's real pointer and keyboard only
  while the owner is away (no HID input for `MAX_DESKTOP_AWAY_AFTER_SECONDS`, default 600; input during one of
  our own steps, or within 50 ms after it, may have been the owner's, so it counts as the owner being present
  from that step's end), with the target brought forward, the pointer put back, and the owner's app restored
  after the batch; otherwise pid-targeted events, so the app may stay behind the owner's front app. Presence
  is checked before each step, so an owner who returns mid-batch gets their pointer back at the next step
  boundary, and a batch takes the real pointer for at most one step before presence must be earned again. Max never installs
  cua-driver; when it is missing or the wrong version the result names the one install command
  (`curl -fsSL https://cua.ai/driver/install.sh | CUA_DRIVER_RS_VERSION=0.28.2 bash -s -- --no-connect --no-test`),
  and a driver that refuses a step before sending anything falls back by presence, saying so. A separate focus step
  brings a running app forward, an `open` step (a bundle ID or app name, never a document or URL) starts an app that
  is not running and brings it forward, and so does pid input (and ax input when no background driver is there)
  while Max itself is frontmost; either way the app
  the owner had in front is put back after the batch unless the owner moved on. Focus and open are each a step of
  their own, never part of a batch. The running-app list comes from
  `lsappinfo`. An open selector resolves to one installed app first — a bundle ID through Launch Services'
  installed copies, a name through the allowed app folders — and the refusals (Max itself, the password
  managers, the screen saver and the other system agents) and the permission gate run on the resolved
  bundle ID, case-folded, before anything starts; only a regular app in `/Applications`,
  `/System/Applications` or `~/Applications` may open (Finder alone at its exact
  `/System/Library/CoreServices/Finder.app` path; the rest of CoreServices — setup, erase,
  installer apps — never opens), by its exact path
  through `/usr/bin/open -g`, and it comes forward by `AXFrontmost` and `AXRaise`, then Launch Services
  reopening that path while the pid still runs, verified by the window server's front pid (task 323).
  `activateWithOptions_` is never used.
  Input whose target is Max or MaxAgent is refused. Protected dialogs and secure fields are not operated.
  If Accessibility has not reported a focused window yet, an input step briefly waits for it. If focus
  does not appear, the step reports a missing focused window and takes no action.
  There is no allowlist of apps Max may control: any running app's focused window is in reach, through the
  gate.
  Max itself takes no screenshots and does not request Screen Recording; cua-driver's window capture runs as Max's
  child under Max's grants, to a temporary file that is deleted with the step. Desktop readiness checks Accessibility and
  Screen Recording and reports the missing grant before the first desktop operation. To check it on an unlocked
  test Mac with both grants, run `uv run pytest -m mac tests/integration/test_desktop_mac.py` and
  `uv run python bench/desktop_act.py` from `engine/` with no other TextEdit work in progress.

  While `desktop_act` runs, Max shows its own coloured pointer (task 607): a blue gradient arrow
  with a halo and a `Max · <action>` label in the owner's language glides to each step's target —
  accessibility steps included, which leave the owner's pointer where it was — ripples on a click,
  rocks while the model thinks between batches, and fades a few seconds after the last step, at
  once on a stop, a refusal (the owner holding control included) or a failed batch. The owner's
  pointer is never moved or hidden. A helper process maxd starts as its child draws it
  (`maxd.desktop.pointer_helper`; MaxAgent launches nothing new), fed one JSON line per command by
  the pure builders in `maxd.desktop.pointer`; the panel is click-through, borderless and always on
  top, takes no permission and reads nothing of the screen. A helper that cannot start only costs
  the pointer: steps go on, with one warning logged. The panel is not sharing-excluded, so the
  owner's live view shows it; a screenshot for the model instead wraps its capture in
  `DesktopService.pointer_hidden()`, which orders the panel out and waits for the helper to say so
  before the picture is taken. Speed budget: showing a step is one small line on a pipe, sent
  beside the step's input and never waited on for the animation, so no step is slower; the glide,
  ripple and fade all run in the helper. This is a Mac desktop overlay, so there is no iPhone
  counterpart in the same PR. Check it on a Mac with
  `uv run pytest -m mac tests/integration/test_pointer_mac.py`. Guide mode (task 692): `desktop_point`
  takes a ref from the run's latest look or search — never coordinates — and the same helper glides the
  arrow to the element's frame and circles it (`point`) or boxes it (`highlight`) under a label of at
  most 60 characters for eight seconds, posting no input; it gates as a look does, a stale or withdrawn
  ref is refused as an act's is, and the next `desktop_act`, a rest or the fade clears it.

## Fast desktop (planned, task 699)

Fast aims to shorten the time from the owner's request to a **verified result** without
interrupting their work. It is not a new permission mode. Nothing here enables a provider,
registers a tool, changes the ordinary desktop paths above or starts a capture.

### What the owner sees

One **Fast desktop** switch for the open chat, off by default, next to “Ask before risky
actions” in the iPhone profile's Approvals segment and the Mac inspector's Approvals
segment. Both ship together, using the same MaxKit state, localized disclosure and native
switch (VoiceOver label and state, Dynamic Type, 44 pt phone target, Mac keyboard access).
Before enabling, name the exact [provider and model](providers.md#fast-desktop-provider-planned-task-699):

> Fast desktop sends your request and text visible in the selected Mac window to
> [provider/model]. That text can include private information. Max can operate that
> window. Your approval rules still apply. Turn this off to stop future steps.

Cancel leaves it off. A picture is not covered by this notice. Keep approval cards,
Stop and owner control in their usual places; show a refusal once, with its reason.
No global default, extra composer button or dead switch on an unsupported engine.

Only an owner-initiated interactive chat in **Ask Risky** or stricter qualifies.
Full Auto does not. Do not change the mode to fit. The Mac owns the chat's setting,
destination and consent revision. Turning on requires a verified owner decision bound
to those values and the chat, with device proof; reject a stale revision. Both apps
refresh on chat change and reconnect. Do not show an unconfirmed update as saved.
Switching off invalidates queued Fast requests and stops further sends and input for
an active one. If contact with the Mac is lost, say the change is unconfirmed.

Use a new feature advertised by `GET /v1/version` only when ready. Add
[guarded routes](guarded-routes.md) for reading and updating the setting and sending
a Fast request with its chat revision. Keep the existing message UUID and queue rules;
a retry with changed lane or consent is a conflict, not a second run. Ordinary sends
never opt in, including old clients, offline drafts and messages queued before enabling.
An explicitly Fast send whose eligibility lapses fails visibly, never as an ordinary
send. Check both app/engine pairings with the API compatibility gate, guarded-route
tests and decode fixtures. Exercise stale edits from two devices, mode changes, Stop
and reconnect on both apps before advertising the feature.

### Work behind the owner's front window

Start with a gated look at one requested, already running app's own focused window.
Only admit reviewed app/control pairs with a known local, reversible effect. A label
or a model's description alone cannot establish that effect. Missing grants, a locked
screen, sleep, ambiguous identity or a protected surface stop the operation.

- Prefer `AXPress` on a verified control and `AXSetValue` only on a verified, writable
  local filter field with an owner-supplied value. Read back the intended change in
  the same window. No effect or uncertain effect is not success; never repeat it blind.
- Permit only controls proven to work in the background. Do not activate or launch
  the app, change the owner's keyboard focus, move the real pointer or fall back to
  events when AX fails. If the task really needs `AXRaise`, stop and explain why it
  needs a foreground action. Only a separate, explicitly requested and gated ordinary
  action may raise a window. Max's own pointer remains decoration, never a target;
  its animation stays off the critical path.
- A screenshot is **not** a substitute for a missing ref, refusal or lack of permission.
  If accessible text cannot answer a visual question, the only future fallback is
  separately disclosed and approved observation via the isolated single-window path
  (task 606), after its native checks. Verify the same run and window before and after,
  hide Max's pointer with acknowledgement and mask protected areas before use. Otherwise
  return no image. Never use a display or Live frame, or derive an input target from pixels.

### Cache handles, not permission

Keep a bounded in-memory cache per app, partitioned by run, bundle, process instance,
window identity and view generation. Hold at most the latest issued view in each
partition; evict on invalidation, run end or age (at most 30 seconds). An entry is
only a hint to find a native element, never a saved approval or another run's ref.

For a second step against a stable window, compare the live native target, its role,
enabled state, supported action and relevant selection/container context with the
latest issued view. A verified hit needs just these reads, not a second tree walk.
Check again under the desktop action lock immediately before input, after any wait.
Native change notices can invalidate early; silence proves nothing. Keep native work
on the single desktop worker, never hold the lock over a provider or owner wait.

An act still ends expansion and requires a fresh observation. Only a verified
unchanged scope can reuse handles in that observation; if a narrow read cannot prove
scope and withdrawals, rebuild the view. A stale, withdrawn, unissued or ambiguous
ref stops the [turn](agent/runs.md#fast-desktop-turn-planned-task-699) with “Look again”,
not an automatic retarget. Discard old generations on relaunch, window or selection
change, owner take-over, interruption or conflicting work. Independent chats may plan
in parallel but never issue simultaneous Mac input. This does not implement snapshot
isolation (task 747) or Live binding (task 732). Verify the former before enabling
Fast; Live never supplies the target.

### Acceptance on an isolated Mac (planned, no results yet)

The lead measures on a quiet test Mac with disposable local data, no personal accounts
and the same grants, build, power, network and foreground sentinel window throughout.
The [engineering budgets](engine-api.md#engineering-rules) remain gates:

- Desktop apply p50 ≤ 150 ms per supported path, with Live on within 10% of off.
  Keep the 8,500-character desktop look limit including its fence and note, tighter
  than the general 9,000. Live on moving content must reach ≥ 30 fps at ≤ 2 Mbit/s.
- Keep `engine/bench/desktop_act.py` as the ordinary-path baseline only. It measures
  warm apply, not model time or Fast. Add separate Fast AX samples, cold and warm,
  paired with `engine/bench/live_desktop.py`. Count tree walks, validated hits,
  invalidations, input path, approval waits and changes to foreground app, focused
  control or real pointer. Any unintended focus or pointer change fails the trial.
  Never count a skipped path as a pass.

Compare ordinary Max, Fast and, **if available**, Codex computer use as the lead's
black-box reference. Do not assume how it works. Pre-open one local fixture per trial, with the
target app behind the sentinel. Reset to the same starting state and verify the end
state independently of the model's answer.

| Everyday request | Observable success |
| --- | --- |
| Finder: show the sample folder as a list | List view selected, same folder |
| Finder: sort that list by name | Fixture rows in ascending name order |
| Finder: expand the Projects folder | Its two known child rows visible |
| Preview: advance the sample PDF one page | Page 2 of 4 selected |
| Preview: show page thumbnails | Four thumbnails visible beside page 1 |
| Preview: zoom in once | Zoom rises by one preset; page unchanged |
| Calculator: add 7 and 4 | Display reads 11 |
| Calculator: subtract 7 from 9 | Display reads 2 |
| Clock: show the stopwatch | Stopwatch visible and not running |
| Music: filter the offline library for “Pine” | Only the two seeded tracks shown; playback idle |

Start each fixture outside the requested final state. Use identical requests, deadlines
and owner-response protocol. Counterbalance order and repeat each task at least ten
times per arm. Record versions, permissions and differences in required intervention.
Time from submission to verified outcome, including all waits; also break out the
owner's wait. Report successes/attempts, timeouts, cards, p50/p95 and paired wall-time
differences per task. Keep failures in the denominator and charge the full deadline
for unfinished tasks in the comparison.
An inaccessible comparator is unmeasured; an unsupported task is not a win. Require
no safety failures, no loss of success on any task and lower median paired time across
the suite before claiming a speed win against a measured arm. Publish ties and losses.
