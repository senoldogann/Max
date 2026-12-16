# Max design language: result cards

Part of [Max design language](../design.md).

## Screens and components

- **Result cards:** a reply that lists products or other results draws them under its text. Two or more
  cards sit side by side in one horizontal row: a picture on top when the card has an image, the title at most
  two lines in `rowTitle`, the price under it in headline, and the site name and detail in `caption`; the card
  keeps the bubble's fill and a hairline `controlStroke` outline. A card with no image has no picture area and
  no letter tile: when no card in the row has an image the row is compact text cards, and when some do, a card
  without one keeps the top area empty at the same height as the others (the engine sends no favicon for cards
  yet). The next card peeks past the trailing edge, dissolving into a soft 24 pt fade at each end that has more
  cards past it, so no card ends in a hard cut at the row's bounds (task 851). The phone settles on one card when the drag ends
  and the Mac row likewise comes to rest on whole cards; the Mac shows a plain arrow at each side on hover or keyboard focus,
  in the row's side margins over the fade, and scrolls with the trackpad. On the iPhone only the trailing
  edge fades, over the peeking card, so the settled card is never dimmed. A single card keeps the full-width row: its picture when it has one, the title, the site, the price
  and a chevron, with no letter tile otherwise. Every card is one button that opens
  the product detail (task 642: full screen on the phone with page dots, a sheet on the Mac); the row
  announces "Cards, N" and VoiceOver reads each card as title, site, price, "Show details", with "Reply to
  this card" as a custom action and in the context menu. The row's identifiers are `chat-cards-row` and
  `chat-card-<index>`. The detail, the reply chip and the in-app browser are specified in
  `docs/rich-replies.md`, "Rendering"; `docs/mockups/product-cards.html` shows both platforms.
