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
  only bar or the Delete is a pressable part that shows text (known limits below), and a table whose
  cells are its direct children prints whole when a cell of buttons sits beside the changed cell. When
  nothing encloses the changed line the context is the whole view, except for a focused text-entry
  control (text field, text area, combo box, search field), the typing case: with no other text-entry
  sibling it prints alone (a chat composer beside Send); among other fields it prints with the acting
  siblings between it and its neighbouring fields (a pruned to-do item's Delete, a form's Submit after
  the last field). A focused checkbox or button gets no exception. Change detection compares values
  unclipped; the refs actable after a diff are those it prints and those issued before whose element is
  still there, and a diff never crosses runs or windows. An issued ref acts only for the run it
  was issued to: another run naming it is refused like a stale ref, until it looks itself
  (task 353). Known limits: the rule stops at the
  outermost list, table or outline, so any control beside it (a toolbar's Delete, a bare Delete, a Send)
  is carried over when a row inside changes; such a control is taken to act on the selection or the
  window, and the marker says the selection is not shown. When exactly one toolbar or tab group, counted
  together, sits directly in the window after pruning, that bar is taken to act on the selection or
  the hovered item whatever it holds, so a change beside it does not widen; an item's own toolbar that
  is the only bar at window level, such as a hover toolbar, keeps its refs and is not printed. In four
  more shapes a changed item's control keeps its ref and is not printed: a control wrapped together with
  a label, badge or shortcut text; a pressable part of an item that shows text (the item's own
  pressable text, a text button such as a pressable static text "Delete", or a pressable group holding
  its own text); a record that spans two rows,
  and an expanded outline row whose detail row holds the control; a text field that is one item's editor
  in a list whose other items are plain text. Task 396 will withdraw such refs.
  The presentation rules are pure functions in
  `desktop/view/look.py`, the diff context rule in `desktop/view/context.py`. A search of the view exists in `desktop/view/render.py`, but no tool uses it yet.

  The accessibility adapter exposes `desktop_look` and `desktop_act` through the local tools endpoint. It reads a
  running app's focused window. It only acts on refs from the latest view, by accessibility actions and
  pid-targeted events, so the app may stay behind the owner's front app and nothing is activated for a click,
  typing or a scroll. A separate focus step brings a running app forward, an `open` step (a bundle ID or app name,
  never a document or URL) starts an app that is not running and brings it forward, and so does input while Max
  itself is frontmost; either way the app the owner had in front is put back after the batch unless the owner moved
  on. Focus and open are each a step of their own, never part of a batch. The running-app list comes from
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
  The adapter takes no screenshots and does not request Screen Recording. Desktop readiness checks Accessibility and
  Screen Recording and reports the missing grant before the first desktop operation. To check it on an unlocked
  test Mac with both grants, run `uv run pytest -m mac tests/integration/test_desktop_mac.py` and
  `uv run python bench/desktop_act.py` from `engine/` with no other TextEdit work in progress.
