# Max design language: color tokens

Part of [Max design language](../design.md).

## Color tokens

| Token | Light | Dark | Use |
|---|---|---|---|
| `background` | `#FAFAFA` | `#000000` | screen background |
| `surface` | `#FFFFFF` | `#1C1C1E` | grouped cards, sheets, tab bar |
| `surfaceMuted` | `#F2F2F3` | `#2C2C2E` | selected tab capsule and capsule buttons |
| `assistantBubble` | `#EBEBED` | `#1F1F1F` | card, question and mail surfaces inside a reply (assistant text itself has no bubble) |
| `textPrimary` | `#111111` | `#F5F5F5` | titles, body |
| `textSecondary` | `#6B6B70` | `#9A9AA0` | subtitles, timestamps |
| `textTertiary` | `#A1A1A6` | `#6B6B70` | placeholders and disabled controls only, never text the owner must read |
| `userBubble` | `#111111` | `#F5F5F5` | inverted ink fill (capsules, selected rows); the ink chat bubble itself is softer, see themes.md |
| `separator` | `#E6E6E8` | `#2C2C2E` | list dividers |
| `controlStroke` | `#C7C7CC` | `#48484A` | unchecked checkbox and other control outlines |
| `link` | `#2F6FDE` | `#5A93F0` | inline links, PR/issue refs |
| `statusGreen` | `#2E7D46` | `#34A853` | connected and done status dots, "Tracking" section dot |
| `statusBlue` | `#2F6FDE` | same | scheduled status dots, "Goals" section dot |
| `statusAmber` | `#B45309` | `#E3B341` | interrupted, waiting and reconnecting status dots |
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

Section dots are a plain 10 pt filled circle, with no halo. Status dots badged on a bare icon are 8 pt
at its bottom-trailing corner; every status dot token (`statusGreen`, `statusBlue`, `statusAmber`,
`destructive`) clears 3:1 against `background` and `surface` in both appearances (unit-tested), which
is why the light `statusGreen` and `statusAmber` are darkened.

Every switch is the system switch on a `statusGreen` track (`.toggleStyle(.maxSwitch)`, set once at the iOS
root): the ink accent would put the white knob on a near-white track in dark mode.
