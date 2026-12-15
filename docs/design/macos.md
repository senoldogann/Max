# Max design language: macOS

Part of [Max design language](../design.md).

## macOS

Same color tokens and text styles; Mac conventions for size and controls. The frame is
`docs/mac-design.md`: an 84 pt icon rail (avatar with connection dot and approvals badge;
Chat, Search, Feed, Ideas, Goals, Activity, Schedules, then New chat; Settings and the menu
at the foot), the selected destination's column beside it, and the inspector panel (Activity, Approvals,
Live view, Soul and Memory) at the right.

- **Window:** no toolbar and no title text; the traffic lights sit in the rail's top area.
  The chat sits in a centered column at most 720 pt wide (`readableColumn()`), the composer's
  edges level with the bubbles, with a floating "Chats" pill top-left and the status pill
  top-right. Pages carry their own `screenTitle` until the page frame (step 5) lands.
  Chat dress (step 2): bubbles at radius 18 with 16/12 padding and `macChatBody` text
  (16 pt, 1.45 line height; iOS keeps radius 22 and `body`), the composer a floating
  64 pt Liquid Glass pill, hover actions beside a bubble
  (`reply`, `copy`, and `ellipsis` for the same items the right-click menu holds), and date
  separators centered `caption` in the column.
- **Rail:** 24 pt `textPrimary` glyphs, no labels, tooltips and accessibility labels with the
  destination names, ⌘1 to ⌘6 in rail order, ⌘K search, ⌘N new chat. Every icon sits on its own
  glass circle (44 pt) in one container; the selected one's glass is tinted `surfaceMuted`, never
  the accent. Search and the "Chats" pill open
  the chat list panel: a 340 pt popover with the "Search chats" field (28 pt, `surfaceMuted`,
  radius 8, clear button), every chat newest first with preview and relative time, the open
  one selected, and New chat pinned at the foot. A chat row's context menu renames it or
  deletes it ("Delete chat…"), and ⌫ asks the same only while that row has keyboard focus,
  never while typing in search or the composer; deleting the open chat opens the newest
  remaining chat, or a new one. Settings is the one entry at the foot of the rail, below the
  destinations: the `settings` glyph at the rail's metrics, opening the Settings window.
- **Mascot:** the rail keeps its own mascot (capped at 56 pt) in every
  state. The large mascot has one place at a time: the inspector header
  while the panel is open, and the middle of an empty chat while it is
  closed; a chat with messages shows no large mascot.
- **Inspector:** the 420 pt panel of `docs/mac-design.md` step 4 — header (avatar, name,
  connection state, a glass close circle), then Activity, Approvals, Live view and Soul and Memory as a
  glass icon capsule bar on `background`, the choice remembered per window. Wide windows push the
  column; below ~900 pt it overlays with a scrim; a close `x` sits top-right and `Esc`
  closes it. One floating toggle (`panel-right`) at the trailing edge of the chat column
  sits beside the panel it opens in both its states — next to the status pill while the
  panel is closed, alone while it is open. The rail avatar (⌘I), the status pill and the
  menu bar toggle it too; the avatar's badge counts waiting approvals on the pages where
  the status pill is not visible, the Approvals segment badges the ones whose chat card is
  not on screen, and opening it while approvals wait shows them. While the panel is open
  the status pill and the avatar's dot and badge stand down: the header is the one place.
- **Rows and actions:** feed and idea rows use a bare 18 pt glyph in the 40 pt column, with its status
  dot; an idea's actions sit under its
  text. Row actions are 28 pt capsules: the primary one in the chat theme's accent with its on-accent label, the
  others `surfaceMuted` with `textPrimary`.
- **Connection screens:** a spinner with "Starting Max…" until the first connect answers; then "Max is not
  running" or "Max needs an update" as a `MaxStateView` with "Try again", centered in the detail column.

Settings is a `Settings` scene with a
sidebar of sections — first the iOS Settings list in its order (Devices, Permissions, Approvals,
Appearance, Dictation, About, and Privacy while the engine lists data export, plus Skills while the engine
advertises it), then, after a separator, the Mac-only Engine, Quick ask, Claude, Reports and
Setup — opening on Devices. Every section is a `Form(.grouped)`, Permissions
included; Appearance keeps its live preview beside the form and moves it into the form when the window is narrow.
The sidebar has no toggle, its glyphs are 16 pt, and the selected section's name is the window title. No 44 pt
circles or 52 pt settings rows on the Mac; use standard toolbar buttons, list rows and pop-up menus. A device row's
actions sit in a trailing `ellipsis` menu and in its context menu.

The onboarding window is the same grouped form as Setup: background, macOS permissions, power and dictation, each
grant with its status and "Open System Settings" only while it is missing; Calendar and
Reminders offer "Allow…" while macOS has not asked yet, since their panes list only
apps already prompted. "Done" turns on once Accessibility
and Screen Recording are granted; "Not now" only closes the window. The power row says whether the Mac sleeps
while it is plugged in, since a sleeping Mac cannot answer the iPhone, and offers System Settings while it does.

A menu bar item shows status, the live view and the kill switch: a status line with a monochrome Lucide
glyph badged with its status dot and the words in `textPrimary` (idle, working with a task count, needs you with a waiting-approval count, or not
running), a warning row with "Fix" only while Max is not running in the background, "Open Max" and "Show live
view" as Lucide menu rows, and a destructive "Stop everything" that asks before it stops every task. The question
is inline in the panel, not a sheet: no dialog over a menu bar panel, so a mouse click always lands. The item's
state is the app's own, polled for as long as Max runs, so the glyph in the bar and the Dock badge (the needs-you
count) follow work that ends or waits with no window and no menu open; the panel adds the kill switch and refreshes
the agent and install rows only while it is up. Before the first poll the status line says "Max" with a neutral
glyph, because an unknown state is not "not running".
