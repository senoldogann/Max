# Task 627 - result cards as a horizontal row

Branch `feat/task-627-cards-slider`, worktree `/w/wt-627`, based on `origin/main` (`74c6977d`).
Mockup: [task-627-mockup.html](/w/reports/task-627-mockup.html) (open it, toggle Dark top right, hover the
Mac card row).

## Where the cards were drawn

Both apps share one view: `MessageBubble` (`apps/MaxKit/Sources/MaxKit/Chat/MessageBubble.swift`) draws
every `CardList` through `CardsBlock`. The Mac chat column is the same MaxKit chat, so there is no separate
Mac card view to change. The whole task lands in `CardsBlock`.

## Design decisions

1. **Two looks, one pure decision.** `CardRowLook(cardCount:)` returns `.slider` for two or more cards and
   `.singleRow` for one (or none). One card is never a slider: a sideways row would hide the only result.
   A single card keeps the v1 full-width row byte for byte (64 pt letter tile, 3-line title, site, trailing
   price, chevron). `CardRowLookTests` pins the decision.
2. **Card width comes from the type scale.** `@ScaledMetric(relativeTo: .body)` with a 172 pt base on iOS
   and 196 pt on the Mac, so a larger text setting widens the card instead of clipping the title. The
   scaled width is capped to the row's measured width (`onGeometryChange`), so at accessibility sizes a
   card stops at the phone's edge and the row shows one whole card instead of a card cut off by its own
   row. The picture is 0.66 of the card width, so it scales with it.
3. **Picture on top.** The card is a column: a neutral `surfaceMuted` picture block carrying the site's
   initial (today's monogram), then the title at most two lines (`lineLimit(2, reservesSpace: true)`), the
   price in `rowTitle` with monospaced digits, and the site in `caption`. Blank placeholder lines keep
   every card in the row the same height when a card has no price or site. The card keeps the assistant
   bubble fill and the hairline `controlStroke` outline so it still reads as a card on the bubble.
4. **iPhone snaps, the Mac does not.** iOS gets `.scrollTargetLayout()` +
   `.scrollTargetBehavior(.viewAligned)`, so a drag settles on one card while the next peeks past the
   trailing edge. The Mac has no snapping: a 720 pt column shows three cards plus a peek, and the trackpad
   should scroll freely. The Mac shows a 44 pt chrome circle arrow at each side of the row while the
   pointer is over it; the arrows are real buttons, are dimmed at either end, and their focus state
   reveals them too, so Tab reaches them. Enablement comes from the row's scroll edges
   (`onScrollGeometryChange`), not from the leading card's index, so an arrow is never enabled while the
   content has nothing left to show. The focused row also answers left/right arrow keys. Reduce Motion
   turns the arrow scroll animation off.
5. **Accessibility.** The row is one VoiceOver container labelled "Cards, N" (new key, English and
   Turkish) with identifier `chat-cards-row`; each card is one button with the existing spoken label
   (title, site, price, "Open browser") and identifier `chat-card-<index>`. The picture is decorative.
6. **Localization.** New MaxKit keys `Cards, %lld` ("Kartlar, %lld"), `Next card` ("Sonraki kart") and
   `Previous card` ("Önceki kart"), all with Turkish so `LocalizationTests` still covers every key.

## Card images: what I found, and what I did not do

The task asked for the picture to come from the card's `CardImage` media with the monogram as the
fallback. The app side has no way to load that image yet:

- `engine/src/maxd/agent/tools/present.py` still builds every card with `image=None` and says in a
  comment that "v1 ships without the media cache".
- `engine/openapi.json` lists no `/v1/media/{id}` route; the media cache is described as v1.1 in
  `docs/rich-replies.md`, not implemented.
- The app's `CardOut` does not decode `image`, and nothing in MaxKit fetches media bytes.

So the picture slot is built with the site-initial monogram, which is also the specified fallback, and the
card layout is ready for an image. Wiring `CardImage` needs a media cache and route in the engine plus an
authenticated image loader in the app; that is its own task, and faking it here would issue requests to a
route that does not exist. I left it out rather than ship dead or failing code. Suggested follow-up:
"engine media cache and card pictures".

## Files changed

- `apps/MaxKit/Sources/MaxKit/Chat/CardRowLook.swift` (new): the pure single-row/slider decision.
- `apps/MaxKit/Sources/MaxKit/Chat/CardsBlock.swift`: the two looks, the picture/title/price/site card,
  the snapping row, the Mac arrows and keyboard handling, the row/card identifiers, the count label.
- `apps/MaxKit/Tests/MaxKitTests/CardRowLookTests.swift` (new): one card stays a row; two or more slide.
- `apps/MaxKit/Sources/MaxKit/Resources/Localizable.xcstrings`: the three new keys with Turkish.
- `docs/design.md`: new "Result cards" bullet in Chat (row anatomy, peek, snap, Mac arrows, VoiceOver,
  identifiers).
- `docs/mac-design.md`: the Mac's result-card bullet (196 pt cards, hover arrows, key loop, no snapping).
- `docs/rich-replies.md`: the Rendering section now describes the row instead of the stacked list, and
  the stale "image unavailable" sentence is corrected to the letter tile that is actually there.

No `project.yml` change: the new files live inside the MaxKit Swift package, so `xcodegen generate` is not
needed.

## What the lead must check

MaxKit tests, from `apps/MaxKit`:

```sh
swift test --filter CardRowLookTests
swift test --filter LocalizationTests
swift test
```

Builds (from `apps/`):

```sh
xcodebuild -project Max.xcodeproj -scheme MaxIOS -destination 'generic/platform=iOS Simulator' -configuration Debug CODE_SIGNING_ALLOWED=NO build
xcodebuild -project Max.xcodeproj -scheme MaxIOS -destination 'generic/platform=iOS' -configuration Debug CODE_SIGNING_ALLOWED=NO build
xcodebuild -project Max.xcodeproj -scheme MaxMac -destination 'generic/platform=macOS' -configuration Debug CODE_SIGNING_ALLOWED=NO build
```

On the Simulator, with a reply that presents four cards (light and dark, and once in Turkish):

- Four cards sit in one row with the next card peeking; a drag settles on one card at a time and never
  leaves a card cut in half; the transcript still scrolls vertically over the row.
- A card shows the picture block with the site initial, a title of at most two lines (check a long title),
  the price, the site; tapping it opens the browser and Max opens no WebView.
- With a one-card reply the old full-width row is unchanged.
- Dynamic Type at XL and at an accessibility size: the card widens, the title is not clipped, and at the
  largest size one whole card fits the row.
- VoiceOver: the row says "Cards, 4"; each card is one stop with title, site, price, "Open browser"; the
  picture is not a stop. Check the Turkish key resolves ("Kartlar, 4").
- Compare both appearances against the mockup (backgrounds are `background`/`assistantBubble`/
  `surfaceMuted`, no cream, no pills inside cards).

On the Mac:

- Hover the row: both arrows fade in, the one at either end is dimmed; clicking steps one card; the
  trackpad scrolls freely without snapping.
- Press Tab until an arrow is focused (it must become visible while focused) and check the left/right
  arrow keys step the row when it has focus; Return/Space on a focused arrow works.
- Reduce Motion: the arrow step jumps without animation.
- VoiceOver reads the row count, each card and both arrow labels; the row and cards expose
  `chat-cards-row` / `chat-card-0` for a UI test via Accessibility Inspector.
- A wide window shows three cards plus the next peeking; narrowing the window keeps cards whole and the
  row scrolls.
- One-card reply is the old row; light and dark match the mockup.

Known gap to accept or schedule: card pictures stay the site initial until the engine media cache and
`/v1/media/{id}` land (see above).

## Head

792346e6bdc9a9b9e0ff92254b801f6420507ed5
