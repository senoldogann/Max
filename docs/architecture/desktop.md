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
  ancestors below the outermost enclosing container (below the window when there is none) has a control
  among its siblings in the built view, so pruned item grouping (unlabelled groups emit no line) cannot
  leave a Delete outside the printed context, even one a level or two above the changed data; only a
  focused text-entry control (text field, text area, combo box, search field), the typing case, is its
  own context, never a focused checkbox or button. One known limit: a toolbar's Delete beside a table
  acts on the selection, so a changed row prints alone and the marker says the selection is not
  shown — change detection compares values unclipped,
  and the refs kept actable are those whose context did not change, so a control beside changed data
  is never kept without the data it now acts on being shown; a diff never crosses runs or windows.
  The presentation rules are pure functions in
  `desktop/view/look.py`. A search of the view exists in `desktop/view/render.py`, but no tool uses it yet.

  The accessibility adapter exposes `desktop_look` and `desktop_act` through the local tools endpoint. It reads a
  running app's focused window. It only acts on refs from the latest view, by accessibility actions and
  pid-targeted events, so the app may stay behind the owner's front app and nothing is activated for a click,
  typing or a scroll. A separate focus step brings a running app forward, and so does input while Max itself is
  frontmost; either way the app the owner had in front is put back after the batch unless the owner moved on.
  Input whose target is Max or MaxAgent is refused. Protected dialogs and secure fields are not operated.
  There is no allowlist of apps Max may control: any running app's focused window is in reach, through the
  gate.
  The adapter takes no screenshots and does not request Screen Recording. Desktop readiness checks Accessibility and
  Screen Recording and reports the missing grant before the first desktop operation. To check it on an unlocked
  test Mac with both grants, run `uv run pytest -m mac tests/integration/test_desktop_mac.py` and
  `uv run python bench/desktop_act.py` from `engine/` with no other TextEdit work in progress.
