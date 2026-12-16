# Max Mac redesign

This note is the redesign plan for the desktop app, screen by screen, against the owner's
reference assistant app on the desktop, and it describes what `main` ships today. Steps 1–4
(tokens and frame, chat dress, inspector) are built; the chat list panel of step 3
was removed again by task 856, its route and row actions moving to the command palette. Steps 5–10 (page frame,
Feed/Ideas/Activity dress, settings card, search palette, onboarding/offline/menu bar dress,
chat beside a page) are not built; where a section below describes one of them, it says so and
gives the current state first.

The reference was supplied as screenshots that contain personal data, and this repo is public, so
the screenshots are described in words and never committed. Max keeps its own avatar, name and
identity colors; no reference branding is copied. `docs/design.md` stays the shared design
language for both apps (tokens, type scale, icons, chat themes); this note covers only what the
Mac window does with it, and where the Mac needs tokens of its own.

## Where the Mac app stands

Today (`apps/mac/`) the window is the reference's frame: an 84 pt icon rail (avatar, Chat,
Search, Feed, Ideas, Goals, Activity, Schedules, New chat, then Settings and a menu at the
foot), no toolbar and no title text, the selected destination in a centered column beside the
rail, the floating status pill over the chat, the chat list in the `⌘K` command palette
(task 856; there is no Chats pill or panel), and a
inspector (Activity, Approvals, Live view, Soul and Memory; 420 pt until its edge is dragged)
that pushes the column on wide windows and overlays it below 934 pt. The chat column is at most 720 pt wide. The content
pages carry their own `screenTitle` in the same readable column until the page frame (step 5)
lands. Settings is still a separate `Settings` scene window with its own sidebar (below); the
modal settings card (step 7) and the onboarding card (step 9) do
not exist yet. No screen gains or
loses features in this redesign; unbuilt parts stay hidden, as `docs/design.md` requires.

## Principles

- **The rail is the navigation.** One narrow icon rail on the left replaces the sidebar list.
  Everything else floats over a calm, near-white (`background`) window with no visible toolbar
  chrome.
- **Content sits in a centered column.** Chat text, lists and pages never stretch to the window
  edge; each screen has a maximum column width and centers in the space the rail and inspector
  leave it.
- **Mac conventions stay.** Traffic lights, keyboard shortcuts, menus, tooltips, resizable
  window, `Esc` closes panels, right-click menus where rows have actions. The reference look
  does not remove Mac behavior; it removes Mac chrome.
- **One accent per screen**, from the chat theme (`docs/design/themes.md`), not a fixed blue. The send
  button, links and selection take the theme accent; status colors keep their tokens.
- **Shared screens, Mac frame.** MaxKit screens (chat, goals, schedules, activity) keep their
  sessions and rows; the Mac app supplies the frame, the column widths and the floating chrome.
  iOS is unchanged except where a shared token is added.

## Window frame and icon rail

Max has one main window. File → New chat (`⌘N`) starts a chat when that window is
key and ready; it never creates another window. The Dock and menu bar reopen the
main window after it closes.

The window is full-height `background` with no toolbar background and no title text. The traffic
lights sit in the rail's top area, over the background, as in the reference.

The rail is 84 pt wide, separated from the content by a hairline (`separator`). From top to
bottom:

- **Avatar.** Max's round avatar (the appearance setting's size is capped at 56 pt in the rail),
  centered, shown only where no large mascot does — off the chat (owner, 2026-12-16, task 854,
  superseding task 795). In chat the mascot is in the chat itself, so the rail
  keeps the avatar's empty space (the destinations do not move) and ⌘I; the chat column's toggle
  pill and the panel's close `x` are the visible way to the inspector. Where the avatar shows,
  clicking it opens the avatar menu: Approvals while any wait (the inspector on its
  Approvals segment, matching the badge below), Soul and Memory (the inspector on its
  Memory segment) and the avatar background picker (task 854, the menu the inspector
  header's avatar carried before
  the mascot moved into the chat). The inspector itself toggles from the floating pill and ⌘I,
  which sits on a hidden button in the rail so it works from every destination. One place per thing (the
  owner's decision, task 262): on those pages, where the status pill is not visible (Feed,
  Ideas, Goals, Activity, Schedules), a status dot on its lower-right edge carries connection
  state: `statusGreen` connected, `statusAmber` reconnecting, `destructive` not running. In
  chat the status pill carries the state instead; the inspector header names it only when
  something is wrong, never "Connected" (task 854).
- **Destinations, vertically centered**, 24 pt Lucide outline icons, no text labels:
  Chat (`message-circle`), Search (`search`), Feed (`newspaper`), Ideas (`lightbulb`),
  Goals (`square-check`), Activity (`list`), Schedules (`clock-3`), then a thin divider and
  New chat (`square-plus`). Search opens the command palette (below) rather than a page.
  Every glyph has a 44 pt hit area. The selected destination uses the chat accent,
  the others secondary ink. Hover and press change ink rather than adding a disc. Every icon has a
  tooltip and an accessibility label with the destination name, and a keyboard shortcut
  (`⌘1`…`⌘6` for the pages in rail order, `⌘K` search, `⌘N` new chat).
- **Badges.** Approvals waiting shows a count badge on the avatar
  on the same pages as the status dot, because approvals have no rail icon of their own; the
  badge clears when the queue empties, and while it shows the avatar menu's Approvals item
  is the way in (task 854). In chat the status pill reads "Approval needed"
  instead. No other badges.
- **Bottom:** Settings (`settings`, opening the Settings window) and a menu (`menu`) holding
  the app version ("Max \<version\>") and Stop everything, disabled while maxd is unreachable.
  There is no Check for updates row and no update dot: the updater has no screen yet, so
  nothing dead is shown.

Narrow windows: below 934 pt the inspector overlays instead of pushing (below), and below
~640 pt the chat column takes the full width beside the rail. The rail never collapses; at
84 pt it is already the collapsed form.

## Chat

The chat is the home screen and the one the reference leads with.

- **Floating pills.** No top-left pill: the chat list is reached through Search (owner,
  2026-12-16, task 856). Top-right, the status pill: connection state and,
  while a run works, the status line in words ("youtube.com'da geziniyor", "Onay gerekiyor" in
  the approval accent). When idle and connected it reads "Connected" with a green dot; clicking
  it opens the inspector. On "Approval needed" a card waiting in the open chat scrolls into
  view instead, and only an approval from another chat opens the inspector's Approvals
  segment. While the inspector is open the pill is hidden. This
  is the status line's home. The Reconnect action lives in this pill's menu when disconnected.
- **Header.** None on the Mac (the owner's one-place decision, task 262, superseding decision
  6 below): no name pill at the top of the chat. With the inspector closed the mascot stays in
  the chat (owner, 2026-12-16, task 854, superseding task 795), as on the iPhone — centred
  above the quiet prompt of an empty chat, bobbing gently and still under Reduce Motion
  (task 537), and at the top centre of the column once the chat has messages, at the size chosen
  in Appearance settings (56 to 112 pt); the clear top bar the pills stand on grows to that size
  and holds it. While the inspector is open the mascot moves into the inspector header, above
  the name, and is not shown in the chat column (owner, 2026-12-16 21:38, task 897), so it
  never covers the transcript; the top bar then keeps only the pills' height. One mascot on
  screen at a time; the move cross-fades, instant under Reduce Motion. The rail avatar stands
  down in chat (see Avatar above).
- **Column.** The transcript is centered, maximum 720 pt wide. Date separators are centered
  `caption` timestamps between groups, as today.
- **Bubbles.** Which side wears a bubble is the Message bubbles appearance setting (task 805): Only
  mine (the default) keeps assistant messages plain left-aligned text on the background at the column
  width, no bubble (task 682), and owner messages right-aligned in the chat theme's bubble color, soft
  grey in the default ink theme; All bubbles the assistant's text too (`assistantBubble` fill, radius
  20, padding 10 vertical / 14 horizontal, at most 88% of the column); None leaves the owner's text
  plain and right-aligned in `textPrimary`. The owner bubble's Mac radius is 18 pt (iOS keeps 22),
  padding 16 horizontal / 12 vertical, and the chat text size is its own Mac style (see Tokens) with
  1.45 line height. Rich cards never share a line with message text in any style: they render as their
  own block under the text, as wide as the column, never beside the text or inside the text bubble. A
  clear top bar the floating pills' height keeps the first row below
  them, with the soft edge fade under it. Action cards, the live browser card, approval cards
  and the "Waiting in line" caption keep their current content and take the column width.
- **Result cards.** A reply's result cards draw as the shared sideways row
  (`docs/design/result-cards.md`): three cards in the 720 pt column with the next peeking, a
  196 pt card growing with Dynamic Type, and a plain arrow at each side on hover or
  keyboard focus. A short underline marks the focused card instead of a ring around the row.
  The arrows are buttons in the key loop and
  the focused row answers the left and right arrow keys; the trackpad scrolls the
  row with no snapping, since a Mac window shows several cards at once. One card
  keeps the shared full-width row.
- **Product detail** (task 642). A click on a result card opens a sheet over the chat, about
  560 × 720 pt, `background` fill: a close icon top-right, the large picture, the brand or
  store, the title, the price with the original price struck through, "Buy with Max" as the
  primary capsule, a Reply icon and a `…` menu (Open page, Copy link, Share), and at the
  bottom the previous/next plain arrows exactly centred with the page dots between them
  (dimmed at either end, task 796). The left and right arrow keys page
  through the reply's cards; Escape closes. A sheet rather than the inspector: the inspector's
  segments stay about the run, and the detail belongs to one reply.
- **Reply chip.** "Reply" sits in a message's right-click menu and hover actions, ⌘R replies to the
  most recent message, and "Reply to this card" sits in each card's menu and in the detail. The chip
  sits above the composer pill in the column: who it answers, the snippet or the card's title and
  price, and an `x`; Escape clears it while it shows.
- **In-app browser.** An `https` link in a reply or a card opens in a sheet over the window (at
  least 720 × 520 pt) instead of the default browser: a toolbar with back (`⌘[`), forward (`⌘]`),
  reload (`⌘R`), the page's host centered, "Open in browser" as a secondary capsule and a close
  `x` (`⌘W`, Escape). The web view keeps no cookies or storage (a non-persistent data store) and
  has no script message handlers; a link that asks for a new window loads in the same sheet.
- **Suggested replies** render as dashed-outline rounded boxes under the assistant reply
  (1 pt dashed `controlStroke`, radius 12), stacked full-width, when the engine offers them.
  Until the engine sends suggestions, nothing shows.
- **Hover actions** (task 796). Hovering a reply shows small plain icon buttons in a row
  under it, left-aligned with its text: reply, copy, and `ellipsis` for the rest, no
  background plate. The row is always in the layout, only faded, so revealing it never
  shifts the text. The owner's bubble reserves no row: hovering it shows the same icons
  overlaid beside the bubble, over the column's empty side. Tabbing to a button reveals
  them too, and every action is also in the right-click menu.
- **Composer.** A floating Liquid Glass pill at the bottom of the column, 64 pt tall: `plus` on the
  left (hidden until attachments work, per the unbuilt-parts rule), placeholder "Message", `mic` on
  the right; with text present, a prominent-glass round send button tinted with the theme accent
  replaces the mic. The transcript scrolls under it with
  the soft bottom edge effect. `Return` sends, `Shift-Return` breaks the line, as today.

## Inspector

The inspector is a panel on the right, 420 pt until the owner drags its leading edge (a slim grip
with the resize cursor; double click resets to 420 pt, VoiceOver adjusts it in steps). The width
is remembered per window, clamped between 280 pt and 45% of the window while it pushes the content
column — never squeezing the chat under 420 pt — and wider only as an overlay that keeps the rail
and a scrim strip in sight. The segments reflow to the width (rows stretch, the Live picture keeps
its aspect); the surface itself does not change. It is toggled from the status pill, the menu bar item, `⌘I`
(a hidden button in the rail, since the rail avatar opens its menu), or the floating
`panel-right` toggle at the trailing
edge of the chat column, which sits beside the panel in both its states. On wide windows it pushes
the content column; below 934 pt it overlays with a scrim. A close `x` sits top-right; `Esc`
closes it.

Header: while the panel is open over the chat, the large mascot above the name at the size
chosen in Appearance settings (owner, 2026-12-16 21:38, task 897; it returns to the chat when
the panel closes), then the name in bold with its rename pencil (opening the Memory segment),
and a status line only when not connected, in its token color — never "Connected" (task 854).
Off the chat the header carries no mascot and the rail avatar opens the avatar menu where it shows
(Approvals while any wait, Soul and Memory, background picker), and ⌘I toggles the panel
everywhere. The header's close `x` is a plain icon, like the panel toggle. Under the header, a glass segmented control with icon
tabs (the waiting count badged on Approvals), in this order:

1. **Activity** (`list`): the schedules summary first — "N scheduled tasks", collapsible with a
   chevron, each row an icon, a bold title, a relative time ("in 1 min") and a gray detail line
   ("Every minute · High token task") — then a "See all scheduled tasks" link that opens the
   Schedules page, then the Today / Yesterday activity timelines: status icon, title, gray
   detail, time. Rows open what they describe (a chat, an approval, a schedule), as the
   Activity page's rows do today.
2. **Approvals** (`shield-check`): the pending queue first, each approval a card with its
   summary, source and Allow / Deny, then the decided history. The segment stands down for the
   approval whose card is already on screen in the open chat (one place per thing), unless the
   panel was opened on it by name. A waiting-notification click opens the chat with this
   segment showing and the row highlighted.
3. **Live view** (`monitor`): the browser / desktop segmented choice. Opening the segment
   or picking a source does not start capture. Before the owner asks for a picture, the panel
   under the switch is the calm centred empty state of the other segments — the `monitor` icon
   in its muted circle, one line naming what is not live yet, and the action as a glass capsule
   (owner, 2026-12-16, task 795); the switch stays, as it picks what the action opens:
   **Open browser** or **Show desktop**.
   A browsing run in this chat can lend its existing frame without another subscription. Leaving
   Live view stops any stream the inspector opened, not the one the open chat still owns. Under
   the picture, its status line ("Live · HD · \<site\>", "You have control" while the owner
   holds the run, or the stream's real state — waiting, idle, ended, stopped — while no frame is
   live), then "Take control" / "Hand back" as the 28 pt accent capsule and "Expand".
   A double click on the picture or "Expand" opens the live viewer in its own window on the same
   shared streams, the panel's only expand path (the picture opens no sheet of its own); the
   viewer starts the picked stream at once. While this panel shows, the in-chat live card hides,
   so the picture never shows twice. The segments carry VoiceOver labels and ⌥⌘1–5 shortcuts.
   Under the picture, while the browser source is picked and the engine lists the
   `browser_teach` feature, the browser-teach panel ("Teach a browser action") shows: start
   recording in a separate Chrome tab, stop, review the recorded steps, name and save the
   action, or discard it. Entering Live view or changing its picker starts neither capture nor
   a lesson; teaching is an explicit action in the panel, and the panel is absent for the
   desktop source and for an engine without the feature.
4. **Soul and Memory** (`fingerprint`): the same two compact document rows as the iOS
   profile, opening the document viewer sheet. The rose and olive colors are confined to the glyphs' tiles.
5. **Library** (`shapes`): the files and photos from chats, newest first under day
   headers, with All / Max made / You sent filter chips; a row opens its chat.

The segment choice is remembered per window. The inspector is also where a run's live view
appears when the owner asks from the menu bar, unchanged.

## Content pages

Not built yet (steps 5–6). Today Feed, Ideas, Goals, Activity and Schedules each carry their
own `screenTitle` in the centered readable column (at most 720 pt) with the screen's own
controls; there is no shared page frame, no 900 pt page column and no `macPageTitle` title in
use, although the tokens exist. The target frame is: a centered column, maximum 900 pt wide; a
large bold title (~34 pt, `macPageTitle`) top-left; a round `ellipsis` button top-right holding
the page's actions (refresh, filters, create where the page has one); content below with the
soft top scroll edge. Rows are bare icons in the 40 pt column (no tiles) or avatars where the screen already has
them, `rowTitle` over `rowSubtitle`, hairline dividers, hover highlight (`surfaceMuted`) and
right-click menus for row actions that today hide behind swipe or buttons.
A row is at least 28 pt tall (`Spacing.macRowMinHeight`, task 670): the 28 pt Mac control size,
macOS standard density, as a floor under today's taller rows.

- **Activity** is the full timeline the inspector segment summarizes: Today / Yesterday (then
  dates), status icon, title, detail, time, and the same row destinations. The page exists
  because the timeline outgrows the inspector; the segment is the glance, the page is the list.
- **Feed** has no prompt card on the Mac today: the page is the post list under its title. The
  "YOUR FEED PROMPT" card (`sectionHeader` caption, prompt text, Edit as a gray pill and
  Generate as a filled accent pill) joins it once the prompt is editable from the Mac, with no
  dead buttons before then. Posts: small icon
  or avatar left, bold title, relative time and `ellipsis` right, body with accent inline
  links, a large rounded image when the post has one, then heart and Discuss actions — shown
  only when they work.
- **Ideas** keeps its rows (bare icon with its status dot, title, detail) in the page frame, with the create actions the
  screen already has in the `ellipsis` menu and as a filled pill beside the title when the
  list is empty.
- **Goals** shows a "Tracking" status line with a green dot, then checkbox rows (24 pt square
  checkbox, radius 6, title plus gray detail line, trailing `ellipsis`), grouped as today,
  then "Create a goal" with the category icon rows (Health, Relationships, Finance, Career,
  Interests, Productivity, Something else), each with a chevron. The shared `GoalsScreen`
  keeps its session; the Mac frame supplies the column and title.
- **Schedules** lists recurring (`clock-3`) and one-off (calendar with the yellow badge) rows
  with title, detail and next run, create in the title row as a plain plus, the same control as the iPhone, and the existing
  create sheet restyled as a centered card. It stays a rail page, not only an inspector
  segment, because creating and editing need the width — the same reason it is a sidebar
  destination today.
- **Approvals, Permissions and Devices have no page.** Approvals live in the inspector;
  Permissions and Devices live in Settings. Nothing unbuilt (Spaces, channels) gets a
  rail icon or a page until it works end to end; the rail gains its icon with the screen.

## Search

`⌘K` (or the rail's search icon) opens the command palette: a floating card centered over
the window with a search field, then "Recents" rows (icon, title, gray snippet, time)
before typing, or the chats the engine's `query` matched, ranked title first. It is the
chat list's one route since task 856 removed the "Chats" pill and panel. Recents cap at
eight and results at twelve; while the cap hides chats, a "Show all chats" row under the
list lifts it in place, reachable with the arrows and `Return` like any row. A row's
context menu and VoiceOver actions rename (the panel's inline editor, 1–120 characters),
pin and delete (the shared confirmation naming the chat) — the panel's row actions, moved.
`↑`/`↓` move, `Return` opens, `Esc` or a click on the scrim closes. The target (step 8)
also matches goals, schedules, settings sections and destinations locally; until those
exist, the palette searches chats only and says so in its footer, with no dead rows.

## Quick Ask and the live viewer

Quick Ask is the global-shortcut panel (560×168 pt) that floats over the owner's current app on
every Space without activating Max. It wears the palette's dress: a `surface` panel at radius 24
(`Radius.panel`) with a `separator` hairline and the window's own shadow. The header is the chat
icon, "Quick ask" and the shortcut that opened it; the field reads at `macChatBody`, the size of
the composer it feeds, and `⌘Return` sends while `Esc` (or a click outside) closes it and returns
focus to the app underneath. Cancel and Ask are the 28 pt Mac capsules, Ask in the theme accent.
Sending brings the main window forward with the reply; the shortcut itself is set in
Settings → Quick ask.

The live viewer has two dresses, by surface. In its own window (the inspector's "Expand" or a
double click on the picture) it is the near-white sheet dress on `background`: the "Live view"
title, the Browser / Desktop choice, the picture and its caption and controls, sharing the
inspector's streams so closing it stops nothing behind it. The window hides its title bar, so the
in-content title is the only one and the traffic lights float over the background; before the
inspector hands it a stream it shows the shared empty state (`MaxStateView`, `monitor` icon)
instead of a plain line. The full-screen viewer, opened from a picture's expand control, is the
black dress the iPhone shares: the picture on black between scrimmed title and footer bars (name
and close above, age and zoom readout below), pinch, drag and double-click to zoom — and on the
Mac also `⌘+` / `⌘-` to step the magnification about the center and `⌘0` to return to fit.

## Settings

Today Settings is a separate `Settings` scene window, opened with `⌘,` or the rail's settings
icon and opening on Devices: a sidebar of sections (180–200 pt, 16 pt glyphs, no sidebar
toggle) beside the selected section's grouped form, whose name is the window title. The first
sections mirror the iOS Settings list exactly — same items, same order, same names, from
`SettingsCatalog`: Devices (`smartphone`), Permissions (`hand`), Appearance (`brush`),
Dictation (`mic`), About (`info`), then Privacy (`shield-check`, listed only while the engine
lists the `data_export` feature) and Skills (`list-checks`, listed only while a compatible
engine advertises skills). After a separator come the Mac-only sections: Engine (`plug`), Quick
ask (`message-circle`), Claude (`zap`), Reports (`message-square-warning`) and Setup
(`list-checks`).
Nothing unbuilt is listed; a section behind an optional engine route stays out until the engine
lists it, so no row opens a screen whose first call would be refused. There is no Log out — Max
has no account — and no engine version or Check for updates row.

Permissions rows keep their honesty: Max reads macOS grants without changing them, so those
rows show the status and an "Open System Settings" action rather than a fake dropdown.
Appearance keeps its live chat preview beside the form, moving into the form when the window is
narrow; the choices are the per-device `AppearanceSettings`, and the whole window, rail and
inspector recolor together. Message bubbles (Mine only, All, None; task 805) is a row of that form
with its segmented control in the trailing slot, and changing it restyles the open chat at once. Devices lists paired devices as grouped rows with proof state and
their actions in a trailing `ellipsis` menu; pairing keeps its current flow. Dictation is the
language choice; Setup is the onboarding checklist as a pane.

The target (step 7, not built) is a centered modal card over the dimmed app (~940×700 pt,
radius 28, `surface`), opened the same way and closed with `Esc` or the close `x`, replacing
the separate window: the same sections in a ~240 pt left list (selected row a soft
`surfaceMuted` fill, radius 10), and grouped rounded `surfaceMuted` cards with `sectionHeader`
captions in the right pane. Future sections (connectors, wallet, credentials, channels, data
controls, help, legal) join the list when their screens exist, in the reference's order.

## Onboarding, offline and update screens

Today onboarding is a welcome window holding the same grouped form as the Setup pane:
background, macOS permissions, power and dictation, each grant with its status and "Open
System Settings" only while it is missing; "Done" turns on once Accessibility and Screen
Recording are granted, and "Not now" only closes the window. The target (step 9, not built) is
a centered card in the settings language (~640 pt wide, radius 28) over the dimmed window:
avatar and name at the top, then the grant steps as grouped rows (icon, title, status,
action), the dictation model row, and one filled pill to continue; the welcome window and its
launcher keep their behavior, only the dress changes.

The connection screens are a spinner with "Starting Max…" until the first connect answers,
then "Max is not running" or "Max needs an update" as a `MaxStateView` with a filled "Try again"
pill, centered in the detail column. The sleeping-mascot avatar sits above the title on the not-running screen only
(task 665); needs-update keeps the shared state's icon. The offline chat keeps the cached
transcript and composer, with the status pill showing the disconnected state and its Reconnect
action; no toolbar appears. The screen tour photographs starting, not-running, needs-update
and the pairing sheet/prompt (the connection screens pinned by the test-mode fixture).

## Menu bar

The menu bar item keeps its contract from `docs/design/macos.md`: a status line with a
monochrome Lucide glyph and its status dot, and the words in `textPrimary` (idle, working with a task count, needs you
with a waiting-approval count, or not running), a warning row with "Fix" only while Max is not
running in the background, "Open Max", "Show live view" and "Report a Problem…" as Lucide menu
rows, and destructive "Stop everything" with the inline question (no dialog over a menu bar
panel). There is no pending-approvals row: the status words and the Dock badge carry the count.
The item's state is the app's own, polled every 5 seconds for as long as Max runs — runs in
flight, waiting approvals and the feed in one poll — so the glyph and the badge follow work
that ends or waits with no window and no menu open; the open panel only refreshes the agent and
install rows, every 3 seconds while it is up. Before the first poll the status line says "Max"
with a neutral glyph, because an unknown state is not "not running". The step 9 restyle to the
card language (`surface`, radius 16, rows with 24 pt icons, hairline dividers) is not built.

## Chat beside a page

Not built (step 10). When the inspector or a page is open on a wide window, the chat can stay
as a left column (~560 pt) beside it, composer at the column's bottom — the reference's
side-by-side. It needs the chat column and the page column to share the window without either
owning the rail selection. The live view is the first candidate (watch the browser beside the
chat that drives it), then Soul and Memory documents. Until then, the inspector pushing the
chat column is the side-by-side the app has.

## Tokens

Colors reuse `MaxTheme.ColorToken` unchanged — `background` is already the reference's
near-white, `surfaceMuted` the selection fill, `separator` the hairlines.
Dark mode follows the appearance setting with the existing dark pairs. The Mac tokens live in
`MaxTheme` beside the shared ones:

| Token | Value | Use |
|---|---|---|
| `Spacing.railWidth` | 84 | icon rail |
| `Spacing.railIconSize` | 24 | rail glyphs (existing `rowIconSize`) |
| `Spacing.railSelectionSize` | 44 | rail icon hit area |
| `Spacing.chatColumnWidth` | 720 | transcript and composer column |
| `Spacing.pageColumnWidth` | 900 | content pages |
| `MacInspectorWidth.defaultWidth` | 420 | inspector panel, until the owner drags it |
| `Spacing.composerHeight` | 64 | composer pill |
| `Spacing.macRowMinHeight` | 28 | Mac content-page list rows, minimum height |
| `Radius.bubbleMac` | 18 | Mac owner bubble (iOS keeps 22) |
| `Radius.panel` | 24 | command palette, grouped cards (existing `card`) |
| `Radius.modal` | 28 | settings and onboarding cards |
| `Spacing.macStatusPillMaxWidth` | 320 | status pill cap, middle-truncated (iPhone 240) |
| `Spacing.railAvatarMinSize` | 44 | rail avatar floor under the 56 cap |
| `Spacing.macTranscriptTopInset` | 60 | first transcript row clears the floating pills |
| `Radius.composerMax` | 24 | composer corners cap as the draft grows |
| `Radius.questionRow` | 12 | question choice rows on `ChatCardSurface` |
| `Shadow.pill*` | opacity 0.08, radius 12, y 4 | floating pills and panels (softer than `Shadow.circle*`) |
| `Shadow.modal*` | opacity 0.18, radius 32, y 12 | settings card over the scrim |
| scrim | black 0.32 | behind modal cards and the overlay inspector |

Type: the shared text styles stay, with two Mac additions. `macPageTitle` is 34 bold for page
titles (the shared `screenTitle` resolves to the smaller Mac title size and stays for sheets),
scaling with Dynamic Type relative to `largeTitle` from that 34 pt base.
`macChatBody` is the chat text size: 16 regular with 1.45 line height, between the reference's
17 and the Mac's 13 pt body, scaling with Dynamic Type relative to `body` from that 16 pt base,
like every style (task 670). Row titles, subtitles
and captions keep `rowTitle`, `rowSubtitle` and `caption`. Section captions keep
`sectionHeader`. No emoji in chrome; bold monochrome Lucide outline icons at 24 pt, stroke 2.25, bare
with no tile or circle behind them and status only as a small dot or badge, as everywhere.

`Spacing.pageColumnWidth`, `Radius.modal` and the `macPageTitle` style are defined but not in
use until steps 5 and 7 land; the scrim token is in use behind the overlay inspector.

Components: `AvatarView`, `Composer` (the 64 pt pill height and shadow on the Mac),
`MessageBubble` (radius and text style as parameters), the MaxKit screens and sessions, and
`AppearanceSettings` tokens. The Mac components, each in its own file under the 400-line rule:
`MacRail`, `MacFloatingPill` (status), `MacCommandPalette`, `MacPageFrame` (title, column,
ellipsis), `MacSettingsCard`, and `MacInspector` with its segment views. `MacRootView` is the frame that
composes rail, column and inspector; `Destination` and `InspectorPanel` carry their cases,
including `InspectorPanel.activity`.

## Implementation order

One screen per task, one PR per task, files under 400 lines. Each task ships with a Mac UI test
in `apps/uitests/mac/` for its behavior and a screenshot check: the app launched on the fixture
engine at a fixed window size, light and dark, compared by eye against this note (the Mac-only
check t3 runs). A task is not done on a green build alone; the screenshot is the acceptance.

The screenshot evidence is the screen tour (`apps/uitests/mac/MaxMacTourUITests.swift`, run by
`apps/scripts/mac-screen-tour.sh`): one PNG per stop, light and dark, English and Turkish,
uploaded by CI as the `mac-screen-tour` artifact. Its stops are onboarding, chat with history,
the command palette, a pending approval card, the four inspector segments, Activity, Feed, Ideas,
Goals, Schedules, Settings (Devices, Permissions, Appearance) and the menu bar panel. There is
no offline or not-running stop yet, so step 9's offline state has no tour evidence. In CI the
tour runs with `continue-on-error`: it walks the app and saves the evidence, and the findings
are read from the artifact — it is not part of the pass/fail set, and no check compares the
PNGs against this note. The tour export and the parity matrix (`docs/mac-parity.md`) do have
pass/fail checks in `apps.yml`.

1. **Tokens and frame — built.** Mac tokens, the rail, floating pills, centered chat column; sidebar
   and toolbar removed; destinations switch the column. UI test: rail navigation and shortcuts;
   screenshot: chat in the new frame, light and dark.
2. **Chat dress — built.** Bubble radius and text style, composer pill, hover actions, date separators
   in the column. UI test: send and hover-copy; screenshot: long transcript with cards.
3. **Chat list panel — built, then removed (task 856).** The Chats pill and panel are gone;
   the command palette (step 8) is the chat list's one route, row actions included.
4. **Inspector — built.** Header, segments (activity with schedules summary, approvals, live, soul and
   memory), push/overlay widths, badges. UI test: segment switching, approval decision,
   notification open; screenshot: each segment.
5. **Page frame + Goals and Schedules — not built.** Title, column, ellipsis, row hover; the two shared
   screens in the frame. UI test: goal toggle, schedule create; screenshot: both pages.
6. **Feed, Ideas, Activity pages — not built.** Prompt card, post rows, timeline page. UI test: feed
   generate, activity row opens its chat; screenshot: all three.
7. **Settings card — not built.** Modal, section list, grouped cards, Appearance dress. UI test: `⌘,`
   opens, mode and theme change recolor the window, `Esc` closes; screenshot: each section.
8. **Search palette — built for chats.** `⌘K`, recents, chat search, row rename/pin/delete,
   "Show all chats" past the cap; local matches not built. UI test: keyboard open, filter, return
   opens the chat; screenshot: palette with results.
9. **Onboarding, offline, menu bar dress — not built.** Cards and panel restyle, states unchanged. UI
   test: onboarding step states, offline retry, menu bar stop flow; screenshot: each state.
10. **Chat beside a page — not built** (after the owner sees 1–9): chat column beside live view first.
    UI test: open and close keeps both sessions; screenshot: side-by-side at two widths.

## Decisions for the owner

Decided: the lead took all eight on the recommended option, under owner delegation
(2026-12-14). The recommended option is first in each.

1. **Rail replaces the sidebar** (recommended) vs. a collapsible sidebar beside the rail. The
   reference has no sidebar; the command palette covers what the sidebar did (task 856).
2. **Settings as a modal card** (recommended) vs. keeping the separate Settings window. The
   card matches the reference and keeps `⌘,` in the window the owner is looking at.
3. **Inspector pushes on wide windows, overlays when narrow** (recommended) vs. always overlay.
   Pushing keeps the chat column centered in the remaining space instead of covering it.
4. **Chat text 16 pt** (recommended) vs. the reference's 17 vs. the Mac system 13. Sixteen
   keeps the reference's reading size without dwarfing the rest of the Mac UI.
5. **Mac bubble radius 18** (recommended) vs. keeping the shared 22. Eighteen is the
   reference's bubble; iOS keeps 22 either way.
6. **Avatar in both rail and chat header** (recommended) vs. rail only. Superseded by the
   owner's one-place decision (task 262): rail only, no avatar and name pill atop the Mac
   chat, and the connection dot, approvals badge and status pill never show together.
7. **Schedules and Activity stay rail pages** (recommended) vs. inspector-only. Both outgrow
   the inspector; the inspector segment remains the glance.
8. **Dark mode follows the appearance setting** (recommended) vs. light-only like the
   reference screenshots. The tokens already carry dark pairs; the reference simply was not
   shown dark.
