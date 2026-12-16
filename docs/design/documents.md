# Max design language: documents and dark sheets

Part of [Max design language](../design.md).

## Screens and components

- **Document viewer (IDENTITY.md, SOUL.md, MEMORY.md):** sheet on the `background` token in both
  themes, with a collapse circle on the left (a plain "Done" button on the Mac), title centered in
  `sheetTitle`, an Edit control (plain on the Mac, a capsule on iOS) and a plain "…" menu on the
  right holding Reload only, so Edit is offered once (task 905); a quiet `rowSubtitle`
  "About this file" note above the rendered Markdown. A card tap opens
  it on the first click, within 100 ms, even while the file loads: the header and loading state
  paint first, the Markdown rows lay out lazily as they scroll (task 853). The editor page puts
  Cancel (`surfaceMuted`) and Save (`userBubble`) capsules either side of the title and the text in
  a `surface` card.
- **Dark sheets** (e.g. feed instructions editor) use `surface` dark tokens with two equal capsule buttons
  (Cancel, Save) below the card.
