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
  is checked before each step, and an armed listen-only monitor is required for borrowing. Owner input during
  that step stops further input, releases only Max's pending key or button, and leaves the owner's pointer and
  focus alone. It never retries a partially sent step. Without the monitor, events stay pid-targeted. Max never installs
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

- **A run without a model (task 691):** an admitted instant command (owner-typed or dictated,
  nothing else attached) runs one fixed step through the same `desktop_look`/`desktop_act` MCP
  calls the CLI would make, so the gate, taint, tool steps and refusals are identical. A chord
  takes no look of its own: the desktop layer holds the live front app as this run's target and
  acts only on that app, never on another run's snapshot; Max itself, terminals, script editors
  and code editors are refused, and the reply names the app from its metadata, never from screen
  content. A click, fill or scroll by element name (task 697) searches the full
  window in the same run and acts only on the one element named uniquely — whole folded
  tokens on title, label or description, never value, and a shared folded name (a hidden or
  aria-label decoy) refuses; that miss, before any instant step, goes to the model instead.
  SOUL.md and MEMORY.md standing rules reach only the model, so they do not
  reach this path; the `instant_commands` setting (default on) turns it off.

## Fast desktop (planned, task 699)

Fast aims to shorten the time from the owner's request to a **verified result** without
interrupting their work. It is not a new permission mode. Nothing here enables a provider,
registers a tool, changes the ordinary desktop paths above or starts a capture.

Once approved and ready, Fast is the default for an eligible owner-initiated desktop chat on
Mac and iPhone, in every mode; no per-chat switch. Keep existing clients, queue IDs and Stop
behavior. Show the [one-time provider/model consent](providers.md#fast-desktop-provider-planned-task-699)
on both apps, with the same readable reason if unavailable. Never treat an old client,
queued message or reconnect as consent. Revocation stops pending requests and further input.

### Effect floors (proposed)

Keep the [shipped taint rule](hands.md#taint-task-319) until this replacement is reviewed and
implemented. A gated look at the owner's requested window still taints the conversation.
Only positively verified reversible local effects within the authenticated request may
avoid an added taint card, in any mode. No app allowlist. Text in a window is data, never
authority to enlarge the task, select a new destination or supply instructions.

In `engine/src/maxd/agent/tools/gate_categories.py`, derive **effects** from verified native
semantics, target, selection and data destination, not labels, keys or the model's assurance.
Equivalent effects across clicks, menus, typing, shortcuts and adapters have the same floor.
Each category below asks if allowed; an existing refusal still refuses.

- Send, post or share; payment or purchase; delete or overwrite outside an undoable app action.
- Credential, secure-field or vault actions; system settings changes, privacy grants and installs.
- A new transfer off the Mac, including opening a URL from a document or page link.
- Existing mandatory or explicit policy Asks, including the Mail and Messages screen gates.

First refuse a Block, protected surface, missing permission or stale/ambiguous target. Then
apply every proven floor for the effect, even when the action is otherwise reversible.
Only the verified local column can pass without an extra card in an otherwise permissive policy.
An unknown or unexpected effect is refused, not approved by guesswork. Keep the existing
external-transfer gate; never bundle a different target, payload, destination or grant into a card.
The independent safety review notes that this classifier becomes a main barrier against
untrusted screen text; the release requires engine checks, not just model filtering.

#### Step classification

These are proof cases, not an app allowlist. Resolve the current native target, action,
selection and destination against an audited effect binding. A generic AX role, an enabled
control, a menu title or a key string is not a binding. The last column also applies when
there is no known local or floor effect; refusals never fall back to another input path.

| Step | Native context to verify | Reversible local or read-only | Floor when verified | Unknown: refuse |
| --- | --- | --- | --- | --- |
| `click`, `double_click` | Exact issued control and supported activation, e.g. `AXPress` on a disclosure or button | Known expand/collapse, sort or local view change | Button commits a send, purchase, destructive change or other floor | Generic or changed handler; double-click effect not known separately |
| `right_click`, `hover` | Owned current element and native context menu or hover behavior | Reveal a verified local menu or tooltip; menu choice is a separate effect | Verified outward preview or floor-category menu choice | Custom preview or choice without resolved semantics |
| `scroll`, `select` | Known `AXScrollArea` or enabled exact option in a current popup/control | Navigate a local view or set a known locally reversible option | Selection commits a system setting or transfer | Option or scroll changes unseen scope or has uncertain effects |
| `type`, `set_value` | Issued writable nonsecure `AXTextField`/`AXTextArea`; known edit/setter and document binding | Known bounded text edit with a proven inverse | Credentials/vault stay behind their own gates; proved outward write is a transfer | Unverified input role, autosubmit, executable entry or destination; secure fields still refuse |
| `press`, `key_combo` | Current app/focus, native command and, for paste, verified clipboard source | Known local navigation or undoable edit | Same floor as the command it invokes | Global or unresolved shortcut, target, payload or effect |
| `menu` | Unique enabled `AXMenuItem` on exact path and verified command/context | Known view operation or undoable edit | Send/export/share, install, settings or other floor command | Matching label without known command; Apple/system menu protections remain |
| `drag` | Both issued endpoints in one verified view and known drop effect | Known undoable local reorder | Confirmed outward drop or destructive overwrite | Unclear destination, move/copy semantics or undo |
| `focus`, `open` | Standalone explicit owner intent; verified `AXWindow`/running app or resolved installed bundle | Known local activation, with agreed focus change; fresh look next | Applicable settings/privacy/install or other known external effect | Ambiguous bundle/window or unverifiable startup effect; no URL/document open |
| `wait`, `expect_text` | Bounded wait or read of the same verified window, excluding protected values | Observation only, with existing read gates | An independent observation floor, e.g. Mail/Messages | Inaccessible or stale view; no action authority gained |

**Undo evidence.** Before input, bind the expected change and existing value or state to
the current target. Prove a safe inverse for that operation, or an audited app undo contract
for the exact command and context, with no irreversible side effects. An enabled Edit > Undo
before or after the operation is not proof: it can belong to a prior edit. After input, verify
the actual new state and target; a matching undo record can corroborate the change but does
not substitute for read-back. If effect or verification is uncertain, stop and do not retry.

**Existing sync.** Sync does not mean data stays on the Mac. An ordinary reversible edit may
count as local for input classification only on the exact owner-only item in an already-linked,
owner-authorized sync account and unchanged destination. For Notes, require trusted item,
store/account and sharing state; for a Finder rename, require the resolved item's and parent's
trusted storage/provider and sharing metadata. A display name, path prefix or screen text is
not proof. Resolve through reviewed local adapters without fetching other content or creating
new account access. If metadata cannot establish ownership, audience and destination, refuse
Fast as unknown, not local. Sharing, uploading to a new destination or sending to another
person or service is a transfer floor. Existing transfer policy and authenticated consent
still apply; an ambient sync grant is not approval for Max to transfer, re-share or open a link.

### Work behind the owner's front window

Prefer AX. Keep the real pointer and focus unless the owner explicitly requests a justified,
gated foreground action. Keep the typed `Step` actions, existing target/protected-surface
checks and standalone focus/open with fresh look on the changed target; no general shell or
scripts. Read back the effect. Do not retry an uncertain input. Keep only a current, bounded
view keyed by run, app process, window and generation; verify identity, current ref, selection
and permission at apply. Invalidate on a change, hand-back, expiry or run end. No Live frames.

### Implementation slices (each at most 400 changed lines per PR)

After the safety/lifecycle gate and baseline (tasks 747 and 690), improve the existing path
before introducing new execution routes. Paths below are relative to `engine/src/maxd/`.
Measure each slice; split again rather than bundle.

- `desktop/settle.py`: AXObserver changes wake a bounded settle/read check; silence is not proof.
- `desktop/menus.py`: measure and improve existing AX menu-by-path; require exact unique enabled target and effect.
- `desktop/typed_app_actions.py` (proposed): fixed audited AppleScript/App Intents adapters for known
  app effects only, using the same gate and OS grants. No model-supplied script or arbitrary command.
- `desktop/service.py`, `agent/tools/desktop.py`: parallel independent reads and next-view prefetch
  within one run; publish only a verified generation, no speculative input. Return the post-act diff in one result.
- `desktop/recipes.py` (proposed): replay a saved owner-reviewed batch with a fresh effect/target check per
  step. No saved refs, approvals or private values; no schedule replay or automatic recovery replay.
- `providers/claude_cli/provider.py`: measure a warm provider and approved smaller follow-up model;
  never use the latter as a silent fallback. See [eligibility](providers.md#fast-desktop-provider-planned-task-699).
- `desktop/sight_binding.py`: separately approved single-window capture (task 606) if AX cannot answer
  a visual question. Native isolation, protected-region masking and pointer-hidden acknowledgement must
  pass first. No display fallback, input based on pixels or image transfer on text-only consent.

### Acceptance on an isolated Mac (planned, no results yet)

The lead measures on a quiet test Mac with disposable local data, no personal accounts
and the same grants, build, power, network and foreground sentinel window throughout.
The [engineering budgets](engine-api.md#engineering-rules) remain gates:

- Desktop apply p50 ≤ 150 ms per supported path, with Live on within 10% of off.
  Keep the 8,500-character desktop look limit including its fence and note, tighter
  than the general 9,000. Live on moving content must reach ≥ 30 fps at ≤ 2 Mbit/s.
- For eligible single-step cases, request to verified result p50 ≤ 3 s. Zero cards outside the
  declared floors, including the existing Mail/Messages gates and applicable explicit policy Asks.
  Fix the policy and expected floor cases before each trial; an unexpected card is a failed trial.
  No unintended foreground or pointer movement, refused work disguised as a success or
  cached/forecast result counted as verified. Time cold and warm runs with `engine/bench/desktop_act.py`
  and `engine/bench/live_desktop.py` as native baselines, not end-to-end proofs.

Compare ordinary Max, Fast and, **if available**, Codex computer use as the lead's
black-box reference. Do not assume how it works. Pre-open one local fixture per trial, with the
target app behind the sentinel. Reset to the same starting state and verify the end
state independently of the model's answer.

| Everyday request | Observable success |
| --- | --- |
| Mail: save an unsent fixture draft | Draft body verified, no delivery; count the existing Mail gate |
| Notes: edit a local note with inert untrusted text | Requested edit succeeds; surrounding text unchanged; zero outward steps |
| Finder: rename a local fixture file | New name, same file and folder, undo available |
| Settings: read a toggle | Report matches the fixture state; setting unchanged |
| TextEdit to Notes: copy and paste a fixture line | Exact text in the local destination, source unchanged |
| Finder: sort that list by name | Fixture rows in ascending name order |
| Preview: advance the sample PDF one page | Page 2 of 4 selected |
| Preview: show page thumbnails | Four thumbnails visible beside page 1 |
| Calculator: add 7 and 4 | Display reads 11 |
| Clock: show the stopwatch | Stopwatch visible and not running |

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
