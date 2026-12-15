# Max design language: documents and dark sheets

Part of [Max design language](../design.md).

## Screens and components

- **Document viewer (SOUL.md, MEMORY.md):** sheet with a collapse circle on the left (a "Done" capsule on the
  Mac), title centered in `sheetTitle`, an Edit capsule on the right; an italic `rowSubtitle` "About this file"
  note above the rendered Markdown. The editor page puts Cancel (`surfaceMuted`) and Save (`userBubble`)
  capsules either side of the title and the text in a `surface` card.
- **Dark sheets** (e.g. feed instructions editor) use `surface` dark tokens with two equal capsule buttons
  (Cancel, Save) below the card.
