# Max architecture: desktop

- **Desktop:** accessibility snapshot with stable refs, a full view capped at 8,500 characters on every look,
  `desktop_act` with up to 25 steps, accessibility press before pointer clicks. A locked screen or sleeping display
  fails desktop runs fast with that reason; browser-only runs continue. The skeleton view for dense windows exists
  in `desktop/view/skeleton.py`, the diff between looks in `desktop/view/diff.py` and a search of the view in
  `desktop/view/render.py`, but no tool uses them yet.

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
