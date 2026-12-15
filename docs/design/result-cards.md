# Max design language: result cards

Part of [Max design language](../design.md).

## Screens and components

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
