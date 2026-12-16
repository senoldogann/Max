# Max design language: type scale

Part of [Max design language](../design.md).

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
| `macPageTitle` | Mac only: 34 bold at the default size, scaling relative to `.largeTitle` | Mac content-page title |
| `macChatBody` | Mac only: 16 regular at the default size, scaling relative to `.body`, 1.45 line height | Mac chat bubbles and composer |

Line height: system default; chat bubbles use 1.3x (SF Pro's own leading plus 1 pt). Markdown blocks in a bubble
or a document are 10 pt apart, list items 4 pt, and a heading 6 pt above what it introduces. In a bubble every
heading level is `rowTitle`; fenced code is `code` on a `background` rounded rectangle (radius 10, hairline
`separator` border, scrolling sideways); a `---` line is a 1 pt `separator` rule. A table sits on the same
`background` rounded rectangle with a hairline `separator` grid, the header row semibold on `surfaceMuted`, and
12 × 8 pt cell padding; a column is as wide as its widest cell up to 240 pt, past which its cells wrap, and a
table wider than the bubble scrolls sideways inside it. A quote is its blocks beside a 3 pt `controlStroke` bar,
10 pt from the text; a task item's box is the goal checkbox at 16 pt (radius 4).
