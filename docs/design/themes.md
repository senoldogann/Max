# Max design language: chat themes

Part of [Max design language](../design.md).

## Chat themes and appearance settings

Settings → Appearance (the Görünüm tab on the Mac) is one shared screen: a live preview of the chat,
the chat theme, the message bubble style, the avatar's size and background, and the mode (System,
Light, Dark). The choices are per-device preferences, stored as one `AppearanceSettings` value; the
chat, the header, the composer and both app roots read the tokens it resolves to, so nothing
hard-codes its own colors, and changing a choice updates the open chat at once. The defaults are the
original look: system mode, the ink theme, only the owner's messages in bubbles, the 80 pt avatar,
no disc behind it. A stored value from before a field existed decodes with that field's default.

Message bubbles (task 805) is a three-way choice. Mine only (the default) is the original look: the
owner's messages in the chat theme's bubble, the assistant's plain. All gives the assistant's text a
bubble too, an `assistantBubble` fill at radius 20 with 10 pt vertical / 14 pt horizontal padding,
at most 88% of the column. None drops the owner's bubble: plain right-aligned `textPrimary` text.
On the iPhone it is a full-width segmented control under its label in Appearance; on the Mac a
segmented control in the row's trailing slot in Settings → Appearance. Rich cards never share a
line with message text in any style: a reply's cards render as their own block under the text, as
wide as the column (`docs/design/chat.md`).

A chat theme is a swatch with four light/dark pairs: the owner's bubble, the text on it, the accent
(send button, links, selection) and the glyph on the accent. Bubble text, the accent on `background`
and the accent glyph all clear 4.5:1 in both appearances (unit-tested); that is why each dark accent
is a lighter shade than its dark bubble and carries a dark glyph.

| Swatch | Bubble light / dark | On bubble | Accent light / dark | On accent light / dark |
|---|---|---|---|---|
| `ink` (default) | `#EFEFF1` / `#2C2C2E` | `textPrimary` | `textPrimary` | `background` |
| `blue` | `#1D5FD6` / `#2F6FDE` | `#FFFFFF` | `#1D5FD6` / `#7FB0F5` | `#FFFFFF` / `#111111` |
| `violet` | `#6D28D9` / `#7C3AED` | `#FFFFFF` | `#6D28D9` / `#B79CFA` | `#FFFFFF` / `#111111` |
| `teal` | `#0F766E` / `#128277` | `#FFFFFF` | `#0F766E` / `#5EEAD4` | `#FFFFFF` / `#111111` |
| `green` | `#15803D` / `#15803D` | `#FFFFFF` | `#15803D` / `#86EFAC` | `#FFFFFF` / `#111111` |
| `rose` | `#BE123C` / `#E11D48` | `#FFFFFF` | `#BE123C` / `#FDA4AF` | `#FFFFFF` / `#111111` |
| `amber` | `#B45309` / `#B45309` | `#FFFFFF` | `#B45309` / `#FCD34D` | `#FFFFFF` / `#111111` |

Under the swatches, a Custom bubble color row opens the system color picker (task 906): any color
becomes the owner's bubble in both appearances, the bubble text flips between white and black by
WCAG contrast so it always clears 4.5:1, and the accent stays the chosen swatch's. Picking a
swatch again clears the custom color. It is stored with the rest of `AppearanceSettings`, so it
survives restart on that device like every other appearance choice.

The header avatar's size is small 56, medium 80 (default), large 96 or extra large 112 pt. Its
background is System (the transparent mascot alone, nothing behind it) or one swatch: a disc in that
swatch's bubble color behind the transparent mascot, which sits smaller inside it. The clips and the
still are transparent, so the disc shows behind and around the elf. Links inside the owner's bubble take the
bubble's text color; assistant links take the accent.
