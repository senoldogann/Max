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

## Color tokens

| Token | Light | Dark | Use |
|---|---|---|---|
| `background` | `#FAFAFA` | `#000000` | screen background |
| `surface` | `#FFFFFF` | `#1C1C1E` | grouped cards, sheets, tab bar |
| `surfaceMuted` | `#F2F2F3` | `#2C2C2E` | assistant bubble, selected tab capsule, search field |
| `textPrimary` | `#111111` | `#F5F5F5` | titles, body |
| `textSecondary` | `#6B6B70` | `#9A9AA0` | subtitles, timestamps |
| `textTertiary` | `#A1A1A6` | `#6B6B70` | placeholders, section headers |
| `userBubble` | `#111111` | `#F5F5F5` | owner's chat bubble (inverted text) |
| `separator` | `#E6E6E8` | `#2C2C2E` | list dividers |
| `link` | `#2F6FDE` | `#5A93F0` | inline links, PR/issue refs |
| `statusGreen` | `#34A853` | same | connected, "Tracking" section dot |
| `statusBlue` | `#2F6FDE` | same | "Goals" section dot |
| `badgeYellow` | `#E3B341` | same | scheduled-once badge |
| `destructive` | `#E5484D` | same | unread dot, destructive actions |

Section dots are a 10 pt filled circle inside a 28 pt circle of the same color at 20% opacity.

## Type scale (iOS points; macOS uses the same values)

| Style | Size / weight | Example |
|---|---|---|
| `screenTitle` | 28 semibold | "Goals", "Ideas", "Feed" |
| `profileName` | 22 semibold | name under the avatar on the profile sheet |
| `sheetTitle` | 17 semibold, centered | "Settings" |
| `rowTitle` | 17 semibold | goal title, idea title, schedule title |
| `body` | 17 regular | chat bubbles, settings rows |
| `rowSubtitle` | 15 regular, `textSecondary` | goal progress line, activity detail |
| `caption` | 13 regular, `textSecondary` | timestamps, "Every day 10:16" |
| `sectionHeader` | 13 medium, uppercase, tracking +0.5, `textTertiary` | "TABS", "CHANNELS" |
| `cardTitle` | 22 bold, white | "SOUL", "MEMORY" |
| `cardMeta` | 12 regular SF Mono, uppercase, tracking +1.5, white 70% | card subtitle and date |
| `code` | 15 regular SF Mono | inline code in chat |
| `namePill` | 15 semibold | avatar name pill |

Line height: system default; chat bubbles use 1.3x.

## Spacing, radius, size

- Screen side margin 16; list row vertical padding 14; gap between sections 32.
- Radius: chat bubble 22, grouped card 24, sheet 32, image card 24, capsule controls fully rounded.
- Circular corner buttons: 44 pt hit area, 40 pt visual, `surface` with 1 pt `separator` stroke and a soft shadow
  (y 2, blur 8, 6% black). On iOS 26 use `.glassEffect()` on these instead of the shadow.
- Avatar: 80 pt circle at the top center of every main screen; name pill overlaps its bottom edge by 12 pt.
- Bottom tab bar: floating capsule 64 pt high, 16 pt from the screen edges and the home indicator, 5 equal
  slots; the selected slot gets a `surfaceMuted` capsule behind the icon. Icons only, no labels.
- Row icon column: 24 pt icon in a 40 pt column; leading list avatars 56 pt circles.

## Icons

- Lucide outline icons (ISC license), shipped as template SVG assets in the asset catalog, rendered at 24 pt with
  stroke 1.75. Use SF Symbols only where Lucide has no match. Never mix filled and outline icons in one view;
  the only filled glyphs are status badges.
- Mapping used in the reference screens:
  - Tab bar: `message-circle` (chat), `newspaper` (feed), `lightbulb` (ideas), `square-check` (goals),
    `shapes` (library).
  - Profile segments: `list` (activity), `shield-check` (approvals), `monitor` (live view), `clock-3` (schedules),
    `fingerprint` (soul and memory).
  - Settings: `plug` (connectors), `smartphone` (devices), `wallet`, `key-round` (credentials), `hand` (permissions),
    `message-circle` (channels), `bell`, `brush` (appearance), `globe` (browser), `scan-face` (app lock),
    `alarm-clock`, `lock` (data controls), `chevron-right`.
  - Goal categories: `heart`, `users`, `dollar-sign`, `building-2`, `palette`, `laptop`, `circle-dot`.
  - Chrome: `menu`, `ellipsis`, `x`, `share`, `pencil`, `plus`, `mic`, `camera`, `paperclip`, `circle-play`,
    `settings`, `square-pen`, `sliders-horizontal`, `maximize-2`.

## Screens and components

- **Main chrome:** top-left menu button, top-center avatar + name pill, top-right context button (more, filters, or
  an "Invite"-style capsule). Content scrolls under a top blur.
- **Chat:** assistant messages are left-aligned `surfaceMuted` bubbles without avatars; owner messages are
  right-aligned `userBubble` bubbles. Date separators are centered `caption`. Composer is a capsule with `plus` on
  the left, placeholder "Message", `mic` on the right, sitting above the tab bar. Action cards inside the chat (a
  connector added, a scheduled task created) are `surface` cards with a leading icon tile, title, caption and a
  full-width capsule button.
- **Drawer (menu):** title = assistant name (28 semibold); sections TABS (Chat, Feed, Ideas, Goals, Library, each
  icon + 17 regular label, selected row in a `surfaceMuted` capsule), "Create space", CHANNELS, SIDE CHATS. Footer:
  settings circle, search capsule, compose circle.
- **Goals:** `screenTitle`; sections "Tracking" (green dot) and "Goals" (blue dot); rows = square checkbox (24 pt,
  radius 6, 1.5 pt stroke) + `rowTitle` + `rowSubtitle` + trailing `ellipsis`; "Create a goal" lists categories with a
  trailing `plus`.
- **Ideas / Feed:** `screenTitle`; rows = 56 pt illustration + `rowTitle` (two lines max) + `rowSubtitle`
  (four lines max), separated by full-width dividers; section titles at 28 semibold.
- **Library:** segmented capsule "Files | Media"; file rows with a document glyph tile and a type caption.
- **Profile sheet:** close and share circles; avatar with an edit badge; name + connection status (green bolt);
  a capsule segmented bar with 5 icon segments: Activity (timeline rows with a 56 pt tinted icon circle, title,
  detail, time), Approvals (approval history rows), Live view (desktop/browser preview card with an "Open browser"
  capsule), Schedules (recurring = clock glyph, one-off = calendar glyph with a yellow clock badge), Soul and Memory
  (two image cards with a grainy gradient, `cardTitle`, `cardMeta`, date, and a heart or speech glyph).
- **Settings:** sheet with centered title and close circle; grouped `surface` cards, 60 pt rows, leading outline
  icon, `body` label, trailing `chevron-right`.
- **Document viewer (SOUL.md, MEMORY.md):** sheet with a collapse circle on the left, title centered, edit + more
  capsule on the right; an italic `textSecondary` "About this file" note above the rendered Markdown.
- **Dark sheets** (e.g. feed instructions editor) use `surface` dark tokens with two equal capsule buttons
  (Cancel, Save) below the card.

## macOS

Same tokens and type. The Mac window uses a sidebar with the drawer's sections instead of the bottom tab bar, the
chat in the main column, and the profile segments (Activity, Approvals, Live view, Schedules, Soul and Memory) in an
inspector. A menu bar item shows status, the live view and the kill switch.
