# Max design language

The owner's reference is Meta's Muse iOS app. Max follows its structure, type scale, spacing and icon style
closely and stays native SwiftUI on iOS 26 / macOS 26. Max never copies Muse's mascot, illustrations, name or
branding: avatar, illustrations and colors for identity are Max's own.

## Principles

- Calm, white, content-first. One accent per screen at most; color comes from content (avatar, cards, status dots).
- Everything floats: circular glass buttons in the corners, a floating capsule tab bar, rounded sheets.
- Outline icons only, one stroke weight everywhere.
- System font (SF Pro, Dynamic Type). Monospace (SF Mono) only for metadata: dates, codes, card subtitles.
- No emoji in UI chrome.
- One place per thing. A piece of information or a control shows in one place at a time. It moves elsewhere
  only while its own place is out of sight. For example, the Approvals segment lists the approvals whose chat
  card is not on screen; the rail's status dot shows on pages where the status pill is hidden. Before adding a
  second copy, remove or reuse the first.
- Simple, and never at the cost of use. Usability, accessibility (VoiceOver labels, Dynamic Type, contrast,
  Reduce Motion, keyboard on the Mac), speed and performance come before looks. A visual idea that loses any of
  them is changed until it does not.

## Color tokens

| Token | Light | Dark | Use |
|---|---|---|---|
| `background` | `#FAFAFA` | `#000000` | screen background |
| `surface` | `#FFFFFF` | `#1C1C1E` | grouped cards, sheets, tab bar |
| `surfaceMuted` | `#F2F2F3` | `#2C2C2E` | selected tab capsule, state circles and capsule buttons |
| `assistantBubble` | `#EBEBED` | `#1F1F1F` | assistant chat bubble and typing dots (its edge must show on `background`) |
| `textPrimary` | `#111111` | `#F5F5F5` | titles, body |
| `textSecondary` | `#6B6B70` | `#9A9AA0` | subtitles, timestamps |
| `textTertiary` | `#A1A1A6` | `#6B6B70` | placeholders and disabled controls only, never text the owner must read |
| `userBubble` | `#111111` | `#F5F5F5` | owner's chat bubble in the default ink chat theme (inverted text) |
| `separator` | `#E6E6E8` | `#2C2C2E` | list dividers |
| `controlStroke` | `#C7C7CC` | `#48484A` | unchecked checkbox and other control outlines |
| `link` | `#2F6FDE` | `#5A93F0` | inline links, PR/issue refs |
| `statusGreen` | `#34A853` | same | connected, "Tracking" section dot |
| `statusBlue` | `#2F6FDE` | same | "Goals" section dot |
| `badgeYellow` | `#E3B341` | same | scheduled-once badge |
| `onBadge` | `#111111` | same | the glyph on a `badgeYellow` badge |
| `destructive` | `#E5484D` | same | unread dot, destructive actions |
| `cardText` | `#FFFFFF` | same | text and glyphs on the Soul and Memory image cards |
| `soulCardStart`, `soulCardMiddle`, `soulCardEnd` | `#5E4650`, `#7D5A66`, `#8C6B7A` | same | the Soul card's dusty-rose gradient stops; `cardText` clears 4.5:1 on all three |
| `memoryCardStart`, `memoryCardMiddle`, `memoryCardEnd` | `#3F4626`, `#56602F`, `#6E7838` | same | the Memory card's olive gradient stops; `cardText` clears 4.5:1 on all three |
| `cardGrainLight`, `cardGrainDark` | `#FFFFFF`, `#000000` | same | the light and dark specks of a card's grain, drawn at 8% over its gradient |
| `groupedBackground` | `#F2F2F3` | `#1C1C1E` | the page behind grouped settings cards (settings sheet, its pages, report sheet) |
| `groupedSurface` | `#FFFFFF` | `#2C2C2E` | grouped settings cards, lighter than their page in dark mode too |
| `groupedSeparator` | `#E6E6E8` | `#3A3A3C` | hairline dividers inside grouped settings cards |
| `destructiveText` | `#C8333A` | `#FF6369` | destructive words the owner reads, such as "Unpair this iPhone" (4.5:1 on grouped cards) |
| `scrim` | black at 16% | black at 50% | the dim over the live screen while the drawer is open (`Shadow.scrimOpacityLight` / `Dark`) |
| `pictureControl` | black at 45% | same | the circle behind the expand and close controls on a live picture (`Shadow.pictureControlOpacity`) |
| `pictureBarScrim` | black at 60% | same | the dim under the full-screen viewer's top and bottom bars (`Shadow.pictureBarScrimOpacity`) |

Section dots are a 10 pt filled circle inside a 28 pt circle of the same color at 20% opacity.

Every switch is the system switch on a `statusGreen` track (`.toggleStyle(.maxSwitch)`, set once at the iOS
root): the ink accent would put the white knob on a near-white track in dark mode.

## Chat themes and appearance settings

Settings → Appearance (the Görünüm tab on the Mac) is one shared screen: a live preview of the chat,
the chat theme, the avatar's size and background, and the mode (System, Light, Dark). The choices are
per-device preferences, stored as one `AppearanceSettings` value; the chat, the header, the composer
and both app roots read the tokens it resolves to, so nothing hard-codes its own colors. The defaults
are the original look: system mode, the ink theme, the 80 pt avatar, no disc behind it.

A chat theme is a swatch with four light/dark pairs: the owner's bubble, the text on it, the accent
(send button, links, selection) and the glyph on the accent. Bubble text, the accent on `background`
and the accent glyph all clear 4.5:1 in both appearances (unit-tested); that is why each dark accent
is a lighter shade than its dark bubble and carries a dark glyph.

| Swatch | Bubble light / dark | On bubble | Accent light / dark | On accent light / dark |
|---|---|---|---|---|
| `ink` (default) | `#111111` / `#F5F5F5` | `background` | `textPrimary` | `background` |
| `blue` | `#1D5FD6` / `#2F6FDE` | `#FFFFFF` | `#1D5FD6` / `#7FB0F5` | `#FFFFFF` / `#111111` |
| `violet` | `#6D28D9` / `#7C3AED` | `#FFFFFF` | `#6D28D9` / `#B79CFA` | `#FFFFFF` / `#111111` |
| `teal` | `#0F766E` / `#128277` | `#FFFFFF` | `#0F766E` / `#5EEAD4` | `#FFFFFF` / `#111111` |
| `green` | `#15803D` / `#15803D` | `#FFFFFF` | `#15803D` / `#86EFAC` | `#FFFFFF` / `#111111` |
| `rose` | `#BE123C` / `#E11D48` | `#FFFFFF` | `#BE123C` / `#FDA4AF` | `#FFFFFF` / `#111111` |
| `amber` | `#B45309` / `#B45309` | `#FFFFFF` | `#B45309` / `#FCD34D` | `#FFFFFF` / `#111111` |

The header avatar's size is small 56, medium 80 (default), large 96 or extra large 112 pt. Its
background is System (the transparent mascot alone, nothing behind it) or one swatch: a disc in that
swatch's bubble color behind the transparent mascot, which sits smaller inside it. The clips and the
still are transparent, so the disc shows behind and around the elf. Links inside the owner's bubble take the
bubble's text color; assistant links take the accent.

## Type scale

Sizes are the iOS default (Large) Dynamic Type sizes; every style is a system text style so it scales. macOS uses the
same text styles, which resolve to the smaller Mac sizes.

| Style | iOS size / weight (text style) | Example |
|---|---|---|
| `screenTitle` | 28 semibold (`.title`); on the Mac 26 bold (`.largeTitle`) | "Goals", "Ideas", "Feed" |
| `profileName` | 22 semibold (`.title2`) | name heading the Soul and Memory segment, and the drawer title |
| `profileHeaderName` | 20 semibold (`.title3`) | name under the avatar in the profile header |
| `sheetTitle` | 17 semibold (`.headline`), centered | "Settings" |
| `rowTitle` | 17 semibold (`.headline`) | goal title, idea title, schedule title |
| `body` | 17 regular (`.body`) | chat bubbles, settings rows |
| `rowSubtitle` | 15 regular (`.subheadline`), `textSecondary` | goal progress line, activity detail |
| `caption` | 13 regular (`.footnote`), `textSecondary` | timestamps, "Every day 10:16" |
| `sectionHeader` | 13 medium (`.footnote`), uppercase, tracking +0.5, `textSecondary` | "TABS", "CHANNELS" |
| `cardTitle` | 22 bold (`.title2`), uppercase, white | "SOUL", "MEMORY" |
| `cardMeta` | 12 regular SF Mono (`.caption`), uppercase, tracking +1.5, `cardText` at full opacity (dimming it drops the lightest card stops under 4.5:1) | card subtitle and date |
| `code` | 15 regular SF Mono (`.subheadline`) | inline code in chat |
| `namePill` | 15 semibold (`.subheadline`) | avatar name pill |

Line height: system default; chat bubbles use 1.3x (SF Pro's own leading plus 1 pt). Markdown blocks in a bubble
or a document are 10 pt apart, list items 4 pt, and a heading 6 pt above what it introduces. In a bubble every
heading level is `rowTitle`; fenced code is `code` on a `background` rounded rectangle (radius 10, hairline
`separator` border, scrolling sideways); a `---` line is a 1 pt `separator` rule. A table sits on the same
`background` rounded rectangle with a hairline `separator` grid, the header row semibold on `surfaceMuted`, and
12 × 8 pt cell padding; a column is as wide as its widest cell up to 240 pt, past which its cells wrap, and a
table wider than the bubble scrolls sideways inside it. A quote is its blocks beside a 3 pt `controlStroke` bar,
10 pt from the text; a task item's box is the goal checkbox at 16 pt (radius 4).

## Spacing, radius, size

- Screen side margin 16; list row vertical padding 14; gap between sections 32.
- Radius: chat bubble 22, grouped card 24, sheet 32, image card 24, capsule controls fully rounded.
- Circular corner buttons and the avatar sit over a tight top safe-area bar (`safeAreaBar`, which is what makes the
  scroll view draw its soft edge under them; a plain inset does not), not in `ToolbarItem` placements: the
  system toolbar clips the 80 pt avatar to its bar height and draws its glass capsule behind the circles, which
  shows a second ring. The bar holds only clear space of the chrome's height and the chrome is an overlay at the
  same place, because the bar's container clips what draws above it, and the avatar's jumps and rings do. The chrome circles are 44 pt, the touch target size, and so are the sheet and drawer circles;
  the reference draws them all at one size. Chrome and sheet circles are one `surface` fill with a hairline
  `separator` border and a soft shadow (opacity 0.08, radius 8, y 2). The drawer casts a soft shadow to its right,
  on its background only (opacity 0.12, radius 16, x 6). Never use glass for bubbles or cards.
- Avatar: the transparent elf, 80 pt square at the top center of every main screen. The elf is never clipped: a
  jump, a ring or a sparkle draws past the square (framing in `docs/avatar-motion.md`). The name pill tucks 4 pt
  under the square, below the elf's feet, so it never covers the elf.
- Bottom tab bar: the system `TabView` (iOS 26 already draws it as a floating glass capsule) with the icon-only tabs
  (4 while Library is hidden) and `.tabBarMinimizeBehavior(.never)`. No custom tab bar, and the live screen is never
  clipped at its own bounds, so the capsule keeps its full height above the home indicator. The tab view's tint is
  for the tab glyphs; every button inside a tab has an explicit style.
- Main list screens (Feed, Ideas, Goals) share one frame in MaxKit: `MaxScreenScroll` (full-width column, side
  margin, 32 pt between sections, soft scroll edges at the top and under the tab bar, pull to refresh) and
  `MaxScreenHeader` (the `screenTitle` in a row at least 44 pt tall with an optional trailing control), so the title
  sits at the same height on every tab.
- Capsule buttons: `MaxPrimaryCapsuleStyle` (the chat theme's accent with its glyph color, for the one main action)
  and `MaxSecondaryCapsuleStyle` (`textPrimary` on `surfaceMuted`, for everything beside it); both at least 44 pt
  tall, `namePill` labels, 20 pt side padding, dimmed while pressed or disabled. Two side by side are equal width.
- Row icon column: 24 pt icon in a 40 pt column; in the drawer a 32 pt column with an 8 pt gap, so every label
  starts 56 pt from the left edge. Leading list avatars are 56 pt circles.

## Icons

- Lucide outline icons (ISC license), shipped as template SVG assets in the asset catalog, rendered at 24 pt with
  stroke 1.75. Icons are decorative to VoiceOver (`MaxIcon.image`), never read by asset name; a
  control whose only content is an icon carries a spoken label. Use SF Symbols only where Lucide has no match. Never mix filled and outline icons in one view;
  the only filled glyphs are status badges (the profile's connected bolt, `zap-filled`) and the heart and
  speech glyphs on the Soul and Memory cards (white at 50% opacity, the Lucide paths filled in code assets
  `heart-filled` and `message-circle-filled`).
- Mapping used in the reference screens:
  - Tab bar: `message-circle` (chat), `newspaper` (feed), `lightbulb` (ideas), `square-check` (goals),
    `shapes` (library).
  - Profile segments: `list` (activity), `shield-check` (approvals), `monitor` (live view), `clock-3` (schedules),
    `fingerprint` (soul and memory).
  - Activity rows: `message-circle` (chat), `clock-3` (scheduled work), `circle-alert` (failed and
    interrupted runs). On the Mac, Activity is its own rail icon (`list`).
  - Feed rows: `clock`, tinted by status (green done, destructive failed, badge yellow interrupted).
    Ideas rows follow Activity: every kind the engine names draws its own glyph, `message-circle` in
    `textSecondary` for a chat idea and `clock-3` in `statusBlue` for a schedule idea; a kind this build does not
    know draws `ellipsis` in `textSecondary`. "New ideas": `refresh-cw`. Goal row options: `ellipsis-vertical`.
  - Menu bar status: `circle-dot` (idle), `zap` (working), `bell` (needs you), `circle-alert` (not running).
    Menu rows: `app-window` (Open Max), `panel-right` (Show live view).
  - Settings: `plug` (connectors), `smartphone` (devices), `vibrate` (shake to report),
    `message-square-warning` (report a problem), `wallet`, `key-round` (credentials), `hand` (permissions),
    `message-circle` (channels), `bell`, `brush` (appearance), `globe` (browser), `scan-face` (app lock),
    `alarm-clock` (alarms), `user-plus` (invite), `lock` (data controls), `info` (about), `chevron-right`,
    `list-checks` (Mac setup), `chevrons-up-down` (a choice row's pop-up on the phone).
  - Goal categories: `heart`, `users`, `dollar-sign`, `building-2`, `palette`, `laptop`, `circle-dot`.
  - Chrome: `menu`, `ellipsis`, `x`, `share`, `copy` (the Mac bubble hover action), `pencil`, `plus`, `mic`, `camera`, `paperclip`, `circle-play`,
    `settings`, `square-pen`, `sliders-horizontal`, `maximize-2`, `chevron-left` (settings back),
    `chevron-down` (collapse the document viewer),
    `panel-right` (Mac inspector).

## Screens and components

- **Unbuilt parts stay hidden.** The screens below describe the full design. Until a part works end to end, the
  apps leave it out instead of showing a placeholder or a dead control. Hidden today: the Library tab and sidebar
  row, "Create space", the settings rows other than Devices, Permissions and Appearance, and the profile's share circle
  and edit badge. Each comes back with its working screen.
- **Main chrome:** top-left menu button, top-center avatar + name pill, top-right context button (more, filters, or
  an "Invite"-style capsule). The avatar sits fully below the status bar, the name pill sits under the elf's feet, and
  the content scrolls under the chrome: the chrome has no background of its own, and each screen softens its top
  edge with the platform soft scroll-edge effect, so rows fade instead of cutting off under it. The two circles are
  44 pt, and every touch target is at least 44 pt. The name pill is one `surface` shape with a hairline `separator`
  border and 16 pt corners (a capsule while it holds one line), "Max" in `namePill` and no status dot. While there is
  something to say, a second line in `caption` says it: what Max is doing in words from the closed action kinds
  ("youtube.com'da geziniyor"), "Onay gerekiyor" in `link` while a run waits on the owner, or "Bağlı değil" while the
  app has no live connection; when idle, nothing shows. The second line grows down over the content without moving
  the layout, and is capped at 240 pt with the middle truncated. Tapping the avatar or the context circle opens the
  profile; without a live connection the context circle hides and the avatar is not a button. Once the Mac rejects
  the iPhone's token, the whole screen is the avatar with "Bağlı değil" and the pair-again state: no tabs, menu or
  profile. On the Mac the line sits in the status pill over the chat (`docs/mac-design.md`).
- **Chat:** assistant messages are left-aligned `assistantBubble` bubbles without avatars; owner messages are
  right-aligned `userBubble` bubbles. A reply that fits one screen of the chat area stays one bubble;
  only a longer reply shows as two or three bubbles 4 pt apart (separate messages sit 12 pt apart),
  each part about one screen, arriving one after another behind the typing dots with the new part's
  top scrolled to the top of the visible area; history and Reduce Motion show every part at once, and
  the menu and VoiceOver act on the whole message. A scheduled run's turn in its home chat is neither: it is one quiet
  centered `caption` line with the `clock-3` glyph, the schedule's prompt first line and when the run fired
  ("Sabah özeti · 08:30", the day named before today), never the owner's bubble, and it offers no edit or
  ask-again. The reply under it is the run's answer. A picture a message carries — one Max drew for its
  reply, or an image the owner sent — sits in the bubble under its text (a reply with no text is its
  picture alone), at most 280 pt wide on the iPhone and 360 pt in the Mac column, 14 pt corners and a
  hairline edge; its placeholder keeps the picture's shape while the bytes load, and a picture that
  cannot load says so with a retry. Placeholder and picture take the same box, narrowed to the bubble on a
  narrow iPhone, and only a thumbnail sized for that box is decoded. A tap opens it large on black with close
  and share circles (full screen on the iPhone; a window-sized sheet on the Mac that `Esc` closes); sharing
  is how it saves. A long press on the iPhone and a right-click on the Mac offer Open picture and Copy
  picture. VoiceOver names several pictures in one message "Picture 1 of 2". A feed row and a finished run's notification open the
  home chat scrolled to that run's line. Time separators are centered `caption`: the time alone for today, "Dün 11:50"
  for yesterday, "9 Ara 13:26" before that. The typing dots are 7 pt in a bubble as tall as a one-line reply. A
  failure under a message is a 14 pt `destructive` `circle-alert` with the sentence in `caption` `textSecondary`, on
  the side of the message it belongs to. A step refused before any approval card (a policy block, an unreadable
  policy, the owner holding control, a hard deny, or a step that cannot be shown safely on a card) is one row where
  it was refused, drawn like a resolved approval card: the `surface` card, the category's icon tile (the shield when
  the refusal carries no category), the step named as its card would have named it, and the reason in a `caption`
  `textSecondary` line under it, where a resolved card says "Denied" — a policy block naming its categories. No
  buttons: there is nothing to decide. Equal adjacent rows collapse into one. An empty chat shows a spinner while it loads and, in a new chat, the
  mascot centred above a quiet "Bugün ne yapalım?", bobbing gently while
  it waits; Reduce Motion holds it still, and the first message takes it
  away. Composer is one `surface` shape with the chrome circles' hairline and shadow: a 48 pt
  capsule while the draft is one line, growing to five lines with the same 24 pt corners and the text at least
  13 pt inside its top and bottom edges; `plus` on the left, placeholder "Message" ("Çevrimdışı. Max dönünce
  gönderilir." while offline in a chat that exists, where the composer stays writable and the message waits to send;
  "Max çevrimdışı" only where it cannot take text), `mic` on the right, and while Max replies a 36 pt stop circle in
  the chat accent after the mic. While dictation starts or downloads its model, the mic's place shows a spinner
  (the stop circle still follows it, and a draft with text still shows send); while it finishes, one full still
  ring. Both are in `textTertiary`, take no tap and name the phase to VoiceOver,
  so a second tap that does nothing has a reason. Every
  control has a 44 pt touch target. It sits 8 pt under the transcript and 10 pt above the tab bar in a bottom
  safe-area bar with no background of its own, so the transcript scrolls under it and softens at the bottom edge
  the same way it does under the top chrome. While the
  chat shows saved history, a `surface` row under the composer says Max on the Mac cannot be reached, why it
  probably is (the phone offline, Tailscale off, the Mac asleep, or the Mac off the network, with the last time it
  answered), when the chat was saved, and offers "Tekrar dene" as a state capsule. Each sentence of that line starts with a capital in the
  language's own casing, so a saved time such as "şimdi" never opens one. Action cards inside the chat (a
  connector added, a scheduled task created) are `surface` cards with a leading icon tile, title, caption and a
  full-width capsule button. If Max is busy, an owner message still appears immediately with a quiet
  "Waiting in line" caption. The caption disappears when work starts; the current reply stays above
  the waiting turn. Mac and iPhone use the same timeline and send behavior. A long press on the phone and a right
  click on the Mac open the message menu: "Edit" and "Ask again" on the owner's message, "Ask again" on a reply.
  Edit moves the message's text into the composer, which says "Editing your message" in a `surfaceMuted` row
  above it, with a "Cancel" capsule that gives the composer back; sending replaces the message and Max answers
  it again.
  While a run in this chat drives the browser or uses the Mac, the transcript's last item is one live card for the
  picture it used most recently: a globe or monitor header with the "Browser" or "Desktop" title and the current step
  in a 48 pt tile, the live frame at the stream's aspect ratio, and an "Open browser" / "Open desktop" `surfaceMuted`
  capsule that opens the full live viewer on the same shared stream. The card shows only while the run is active
  or waiting on the owner, and goes away when the reply pops in; a run from another chat never shows its card here.
  The card has no animated transitions, and VoiceOver reads its header as "Browser, \<step\>".
  While such a run is live, the main chrome's right side carries a `circle-play` watch button beside the context
  circle; it opens the full viewer. When the live card is scrolled out of view, a mini player floats over the chat
  instead — never both pictures at once: 184 pt wide with a 16 pt radius, a "Live" badge with a `statusGreen` dot,
  the step as a 13 pt caption. It drags freely anywhere in the safe area above the composer, stays where it is
  dropped, and remembers the place per device. One tap shows a `maximize-2` button, a double tap opens the viewer,
  and the `chevron-down` button folds it to a 44 pt "Live" pill that drags the same way and expands on tap. It hides
  when the run ends, and Reduce Motion stills its animations.
- **Attachments:** the composer's `plus` opens the attach menu and picked files wait as chips above the field
  (`docs/composer-attachments.md`); a stored image draws once, as the picture above, and a photo just sent
  shows at the image-card radius (160 pt on iOS, up to 240 pt wide on the Mac) until the chat syncs; a video
  shows as a placeholder at that size — its cached poster when
  it has one, else glyph, name and size — with a play circle and a `pictureControl` expand circle, and
  a file as a glyph, name and size row; appearing downloads nothing, the tap downloads the video and
  plays it inline; tapping the just-sent photo opens the full-screen viewer — black, pinch to zoom,
  `pictureControl` close circle, `pictureBarScrim`
  bar with Save and Share — and expanding the video opens the same black player with Share.
- **Result cards:** a reply that lists products or other results draws them under its text. Two or more
  cards sit side by side in one horizontal row: a picture on top (the card's image, or the site's initial on
  `surfaceMuted` until the engine sends one), the title at most two lines in `rowTitle`, the price under it,
  and the site name in `caption`; the card keeps the bubble's fill and a hairline `controlStroke` outline. The
  next card peeks past the trailing edge, the phone settles on one card when the drag ends, and the Mac shows
  a chrome circle arrow at each side on hover and scrolls with the trackpad. A single card keeps the full-width
  row: a 64 pt letter tile, the title, the site, the price and a chevron. Every card is one button that opens
  the product detail (task 642: full screen on the phone with page dots, a sheet on the Mac); the row
  announces "Cards, N" and VoiceOver reads each card as title, site, price, "Show details", with "Reply to
  this card" as a custom action and in the context menu. The row's identifiers are `chat-cards-row` and
  `chat-card-<index>`. The detail, the reply chip and the in-app browser are specified in
  `docs/rich-replies.md`, "Rendering"; `docs/mockups/product-cards.html` shows both platforms.
- **Drawer (menu):** slides in from the left, with the chat at the right edge. Title = assistant name
  (22 semibold, `profileName`), 16 pt below the status bar; the five tabs as rows at least 40 pt tall in a 44 pt
  touch target, growing with Dynamic Type, under "TABS", the current one in a `surfaceMuted` capsule that overhangs the row content by 10 pt on both sides
  (the side margin sits inside the scroll view, so nothing clips it; the reference repeats the tabs here); "Create
  space" with a `textSecondary` paragraph; CHANNELS, which shows nothing until a channel exists; SIDE CHATS, which
  lists the conversations other than the open one, newest activity first: a 20 pt `textSecondary` `message-circle`,
  then `display_title` (or "New chat") in `body` over a one-line `textSecondary` preview, each at least 52 pt tall,
  its text starting at the 56 pt label inset, then a fixed 16 pt trailing slot: a 12 pt `textSecondary` `clock-3`
  for a schedule's home chat (VoiceOver reads the row as scheduled work), empty for every other row, so every
  title is cut at the same place; a row opens that chat and closes the drawer, a swipe left reveals
  Delete, and a long press offers Rename (a new title, 1 to 120 characters, saved with `PATCH`) and Delete chat.
  Delete is a `destructive` capsule at the row's trailing end: the row keeps its leading edge and gives up to 88 pt
  to the action, so its one-line text is cut at the trailing end and never clipped at the left, and the capsule's
  label shows once the swipe settles.
  The swipe locks to the first movement's direction, so a vertical drag stays the drawer's scroll, and its
  touch-up never opens the chat; VoiceOver offers Delete chat as a row action. Deleting asks first in an alert
  ("Delete this chat?" naming the chat, Cancel, then a destructive Delete) and then sends `DELETE`; a chat still working is refused and the failure line says to stop it first.
  The caption "Chats you start will show up here." stays when there are none; while the Mac cannot be reached
  the caption says the chats come back with the connection, and search and compose are dimmed and disabled.
  The upper part scrolls when the list grows, so the footer stays. Footer: settings circle, search capsule,
  compose circle, one family: the capsule has the circles' `surface` fill, hairline and shadow. The capsule is a real field: it filters the list through
  the engine's `query` 250 ms after a keystroke, and an empty field restores the whole list. The compose circle starts
  a new conversation, shows it in Chat and closes the drawer. Sections are 24 pt apart, and every row icon sits in the
  same 32 pt column, so labels line up at 56 pt. The panel's shadow is on its background only, never on its content.
  The drawer covers 84% of the screen and the live screen slides right by that width, keeps a 24 pt corner radius,
  and takes a black scrim (`scrim`: 16% in light mode, 50% in dark mode, where a light dim is lost on the black
  chat) — never a grey blur. While the drawer is open the live screen's floating chrome (the top circles, the
  avatar and its pill, the composer) fades out, so only the dimmed content strip shows; tapping it closes the
  drawer, and VoiceOver reads it as the "Close the menu" button.
- **Goals:** `screenTitle`; sections "Tracking" (green dot) and "Goals" (blue dot), titles in `textPrimary`;
  rows = square checkbox (24 pt, radius 6, 1.5 pt stroke) + `rowTitle` + `rowSubtitle` + trailing `ellipsis-vertical`
  (20 pt, `textSecondary`); the checkbox and the menu each answer to a 44 pt square without moving off the margins.
  The menu can discuss the goal in Chat (an editable, unsent title and progress draft appended to existing
  text), mark it done or undo completion, add a subgoal, edit it, or delete it. A subgoal can be detached
  without deleting it. Subgoals are indented under parents, preserving order among siblings. A completed
  parent with unfinished descendants stays visible until the whole branch is done. Completed branches sit
  in a collapsed "Completed · n" section with a `chevron-right` that turns 90° when open.
  A divider closes every section. "Create a goal" lists 56 pt category rows: the category glyph in
  `textSecondary`, the label in `body`, a trailing `plus`. The create and edit sheet is a medium sheet: the title
  field and a muted card with the category menu and the tracking switch, then Cancel and Save as equal capsules.
- **Ideas / Feed:** `screenTitle`; rows = 56 pt illustration + `rowTitle` (two lines max) + `rowSubtitle`
  (four lines max), separated by full-width dividers; section titles at 28 semibold. Idea rows carry no inline
  buttons: the whole row is one target that switches to the chat with the idea (its title, then its why on a new
  line) in the composer, focused and not sent; a typed draft is kept, with the idea on a new line under it. A long
  press on iOS, or a right click on the Mac, offers "Hide". VoiceOver reads the title and the why, with the hint
  "Opens the chat with this idea". "New ideas"
  is a 36 pt muted capsule in a 44 pt target beside the title; while Max works on a batch, a placeholder row with a
  spinner tops the list.
- **Library:** segmented capsule "Files | Media"; file rows with a document glyph tile and a type caption.
- **Profile sheet:** close and share circles; avatar with an edit badge; name + connection status: a green
  filled bolt and "Connected", or a muted plug and "Not connected" / "Not paired" (the reason shows once, in
  the segment below, never in the header);
  the avatar level with the close and share circles in the top row (on Schedules the right circle is the
  plus that adds a schedule, mirroring the close circle), the name and connection status
  under it, then a 44 pt capsule segmented bar with 5 icon segments, every glyph in `textPrimary` and the
  selected one on a 36 pt `surfaceMuted` capsule. Each segment starts 16 pt under the bar. Activity: rows
  under "Today", "Yesterday" and date headers (`rowTitle`), each a 44 pt tinted icon circle (chat:
  `surfaceMuted` with a `textPrimary` glyph; scheduled and failed: their color at 15%), a one-line title
  with the `HH:mm` time trailing, and up to two lines saying which side chat or schedule it came from and
  what Max did — never the main chat, and "Replied" only beside another action; no dividers. A run whose step was
  refused before any card carries the same refused line as the chat row, in `caption` `textSecondary` under those
  lines, so a scheduled or goal run nobody watched still says why the step did not happen. Approvals:
  the open chat's ask-first switch, "Waiting for you" cards with equal Deny (`surfaceMuted`) and Allow
  (`userBubble`) capsules, then "Approval history" rows on the background: the localized question, the
  engine's summary in two lines, the source, and a status dot with "status · time". On the iPhone everything on the background (the switch's caption, the headers, the history rows) starts on the screen margin, flush with the switch card's edge; with nothing waiting and no history the segment shows the shared empty state with `shield-check`. Live view: a Browser
  and a Desktop card, each a 16:10 `surfaceMuted` preview with an "Open browser" / "Show desktop" capsule
  at its bottom right; Show desktop streams in place, with Stop in the card's title row. A tap on either live
  picture, or the `maximize-2` control in its corner, opens it full screen: the picture on black, the stream's
  name and a close circle at the top, its Live age and the zoom readout at the bottom (the fit hint until the
  owner zooms, then the percent of the frame's own pixels), pinch to zoom, drag to pan, and a double tap between
  fit and 100%. Schedules
  (recurring = clock glyph, one-off = calendar glyph with a yellow clock badge and an `onBadge` clock;
  a row's `rowTitle` says when in words, "Weekdays at 09:00" ("Weekdays at 9:00 AM" in US English: every
  schedule time follows the locale's own clock, as the system time picker does), over the prompt's first line in `rowSubtitle`
  and a `caption` with the next run and a failed last run; an on/off switch, then the 44 pt ellipsis menu
  with the risky-action mode and delete, read by VoiceOver as "Options for \<prompt\>"; tapping the words
  edits it. Above the rows, a "Pause all schedules" row — clock glyph, `rowTitle`, a switch on the right
  with the same track as a row's own — holds every schedule at once; while it is on, a `caption` under the
  title says that no schedule will start and that tasks already running keep going, and the row is not
  drawn at all while the engine does not list `scheduler_hold` in its version features. With none, a muted clock circle and one
  sentence. The one add control is a 44 pt plus (32 pt `surfaceMuted` circle, `textPrimary` glyph) at the
  trailing end of the title row, or alone on that row where the host names the screen. Creating and editing share one large sheet: a navigation bar with
  Cancel and Create or Save and no title, then the centered `sheetTitle` heading the page (it wraps, never
  truncates, at every Dynamic Type size), then `groupedSurface` cards on `groupedBackground` — the prompt,
  focused on a new schedule, and when: every day, weekdays, weekly with day chips (chosen: `userBubble`
  with `background` text; unchosen: `groupedBackground`, since `surfaceMuted` is the card's own color in
  dark mode), monthly with a day, or once with a
  date, plus a time. Never a cron, a time zone, a goal or a desktop switch; a cron made elsewhere shows
  read-only as Custom until another choice replaces it),
  Soul and Memory (two image cards with a grainy gradient, `cardTitle`, `cardMeta`, date, and a heart or
  speech glyph; white text clears 4.5:1 on every stop; Edit opens SOUL.md's editor directly). The Mac
  inspector's Memory panel stacks the same two cards, one view shared from MaxKit (`MemoryCardView`).
- **Settings:** sheet with a `groupedBackground` page, a centered title and a close circle (`groupedSurface` fill,
  hairline `groupedSeparator` border); `groupedSurface` cards 24 pt apart, 52 pt rows (at least the 44 pt touch
  target; a row with a subtitle adds 8 pt above and below), a 24 pt leading outline icon with a 12 pt gap, so labels
  start 52 pt from the card's edge, a `body` label, and a 20 pt `textSecondary` `chevron-right` on rows that push a
  page (a row that opens a sheet has none). Dividers are hairlines inset 16 pt on both sides. A destructive action
  is its own one-row card a section below, its label in `destructiveText`. Settings ends with the report card and,
  while the engine is connected, that destructive "Stop everything" card: it asks in an alert first, then stops
  every run and says in a `caption` footer how many tasks it stopped or that nothing was running; schedules keep
  their own on/off state, so the hold above is what stops future starts. Notes about a card are `caption` footers
  under it, inset 16 pt. The system navigation bar stays hidden on the root and on every pushed page; the same
  header (centered title, one 44 pt circle: close on the root, back on a pushed page) is pinned above the scroll
  view, so the top inset never changes during a push or pop and the header never scrolls away. The header has no
  fill of its own: each page softens its top edge, as under the main chrome. The problem-report sheet wears the
  same header, titled like the row that opens it, with a full-width 52 pt Send capsule at the bottom.
  Appearance is the shared screen above: phone-shaped live preview (avatar at 60% of header size, two
  assistant and two owner bubbles, composer mock), a horizontal swatch row with a ring on the selected
  swatch, an avatar size pop-up row and background swatches, and System/Light/Dark checkmark rows without icons.
  Permissions lists the policy rows (category title over a one-line description, the choice in a pop-up), one
  footer that explains Default, then the grants with a status word beside a colored dot (green granted,
  destructive not granted, no dot when not asked).
  Dictation lists the languages this iPhone's Speech models dictate in, each named in its own language, with an
  accent check on the current one, and a footer saying the speech becomes text on the device. The list is the
  device's own, so it is longer than the Mac's two-language picker; the choice is stored per device.
  About is one card of value rows without icons or chevrons: the app's version and build, then the version of
  Max on the Mac, which reads "Not available" while no engine answers.
- **Document viewer (SOUL.md, MEMORY.md):** sheet with a collapse circle on the left (a "Done" capsule on the
  Mac), title centered in `sheetTitle`, an Edit capsule on the right; an italic `rowSubtitle` "About this file"
  note above the rendered Markdown. The editor page puts Cancel (`surfaceMuted`) and Save (`userBubble`)
  capsules either side of the title and the text in a `surface` card.
- **Dark sheets** (e.g. feed instructions editor) use `surface` dark tokens with two equal capsule buttons
  (Cancel, Save) below the card.
- **States** (`MaxStateView`, `MaxInlineError` in MaxKit; every screen on both platforms uses them):
  - A full-area state (nothing to show yet, or a load that failed with nothing on screen) sits 48 pt below the
    screen title, centered, at most 320 pt wide: a 56 pt `surfaceMuted` circle with a 24 pt `textSecondary` icon,
    16 pt, the title in `rowTitle` (no period), 6 pt, one or two sentences in `rowSubtitle` `textSecondary`, and at
    most one action 20 pt below as a 44 pt `surfaceMuted` capsule with a `namePill` label. While the action runs,
    a spinner replaces its label and the button is disabled. Empty states use the screen's own icon; failures use
    `circle-alert`.
  - A failure that keeps rows on screen is one `MaxInlineError` directly under the screen title: a 16 pt
    `destructive` `circle-alert`, the sentence in `caption` `textSecondary`, and a "Try again" text button 44 pt
    tall, on a `surfaceMuted` rounded rectangle. Never at the bottom of a long list.
  - On a grouped settings page the circle, the capsule and the inline error take `groupedSurface` instead of
    `surfaceMuted` (`maxStateFill` in the environment), since `surfaceMuted` is the page's own color in light mode.
  - The words come from `ownerFacingErrorText(for:)`: what happened and what to do, never a process name, a status
    code or a response body. Error text is never `destructive`; red is only for the glyph and destructive actions.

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
  64 pt pill (`surface`, hairline, the pill shadow), hover actions beside a bubble
  (`copy`, and `ellipsis` for the same items the right-click menu holds; reply joins
  once replying exists), and date separators centered `caption` in the column.
- **Rail:** 24 pt `textPrimary` glyphs, no labels, tooltips and accessibility labels with the
  destination names, ⌘1 to ⌘6 in rail order, ⌘K search, ⌘N new chat. The selected icon sits
  on a soft `surfaceMuted` circle (44 pt), never the accent. Search and the "Chats" pill open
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
  connection state), then Activity, Approvals, Live view and Soul and Memory as an icon
  capsule bar on `background`, the choice remembered per window. Wide windows push the
  column; below ~900 pt it overlays with a scrim; a close `x` sits top-right and `Esc`
  closes it. One floating toggle (`panel-right`) at the trailing edge of the chat column
  sits beside the panel it opens in both its states — next to the status pill while the
  panel is closed, alone while it is open. The rail avatar (⌘I), the status pill and the
  menu bar toggle it too; the avatar's badge counts waiting approvals on the pages where
  the status pill is not visible, the Approvals segment badges the ones whose chat card is
  not on screen, and opening it while approvals wait shows them. While the panel is open
  the status pill and the avatar's dot and badge stand down: the header is the one place.
- **Rows and actions:** feed and idea rows use a 40 pt tile with an 18 pt glyph; an idea's actions sit under its
  text. Row actions are 28 pt capsules: the primary one in the chat theme's accent with its on-accent label, the
  others `surfaceMuted` with `textPrimary`.
- **Connection screens:** a spinner with "Starting Max…" until the first connect answers; then "Max is not
  running" or "Max needs an update" as a `MaxStateView` with "Try again", centered in the detail column.

Settings is a `Settings` scene with a
sidebar of sections — Devices, Permissions, Appearance and Dictation first, matching the iOS Settings list,
then the Mac-only Claude, Reports and Setup — opening on Devices. Every section is a `Form(.grouped)`, Permissions
included; Appearance keeps its live preview beside the form and moves it into the form when the window is narrow.
The sidebar has no toggle, its glyphs are 16 pt, and the selected section's name is the window title. No 44 pt
circles or 52 pt settings rows on the Mac; use standard toolbar buttons, list rows and pop-up menus. A device row's
actions sit in a trailing `ellipsis` menu and in its context menu.

The onboarding window is the same grouped form as Setup: background, macOS permissions, power and dictation, each
grant with its status and "Open System Settings" only while it is missing. "Done" turns on once Accessibility
and Screen Recording are granted; "Not now" only closes the window. The power row says whether the Mac sleeps
while it is plugged in, since a sleeping Mac cannot answer the iPhone, and offers System Settings while it does.

A menu bar item shows status, the live view and the kill switch: a status line with a Lucide glyph in its tint
and the words in `textPrimary` (idle, working with a task count, needs you with a waiting-approval count, or not
running), a warning row with "Fix" only while Max is not running in the background, "Open Max" and "Show live
view" as Lucide menu rows, and a destructive "Stop everything" that asks before it stops every task. The question
is inline in the panel, not a sheet: no dialog over a menu bar panel, so a mouse click always lands. The item's
state is the app's own, polled for as long as Max runs, so the glyph in the bar and the Dock badge (the needs-you
count) follow work that ends or waits with no window and no menu open; the panel adds the kill switch and refreshes
the agent and install rows only while it is up. Before the first poll the status line says "Max" with a neutral
glyph, because an unknown state is not "not running".
