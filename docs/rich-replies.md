# Rich replies: result cards, question cards, link previews and replying

**Status: design note, for the lead's review. Task #137.** Base: `main` `abedd32`. Revised with the
lead's OpenBot study input (message 1349): item ids from the tool call, a card drawn when its tool
call arrives, the drawn-too-early refusal, and the question card UX. Nothing here is built. No
engine, API or app change ships with this note. Building waits for the feature freeze to end, and
the owner answers the open questions at the end first.

Chat today is text. Markdown is already solved: both apps draw tables, lists, code and headings,
and the table work lands with #233 (Task 199). This note does not design a parser and does not
change how Markdown looks. It adds the four things text cannot carry:

- **Result cards** from research: image, title, store or source, price and a link.
- **Question cards** with 2 to 4 choices, so the owner answers with one tap.
- **Link previews** for a URL in either bubble, fetched by the engine and never by the phone.
- **Replying to a message or to one card**, with the quote above the new message.

Every change is additive. An old app keeps reading `text`, and every card and question is also
written into that text, so nothing is lost when a client does not know the new fields.

## Problem

- A research answer is a paragraph with URLs. The card the owner wants, with an image, a title, a
  store and a price, has no type, so the answer reads as a list of links.
- A URL in a bubble shows nothing before a tap. A preview drawn by the app would fetch the page
  from the phone, which reveals the owner's IP and the time they read the message.
- The owner cannot point a new message at an earlier one, or at one card in a list.
- Max can only ask a question in prose. The owner has to retype one of the answers, and the reply
  does not show which one they meant.
- A done action has a card only when Swift code builds it (`ActionCard`). A reply cannot ask for
  one, so every new card would need an app release.

## Scenarios

| The owner's question | What the reply needs |
| --- | --- |
| "Find good headphones under $200" | Three result cards: image, title, store, price, link |
| "What did you say about the deploy?" | The quoted message above the owner's new question |
| "Which one should I pick?" | Two to four choice rows, one tap to answer |
| "Is this page any good?" | A preview card with icon, title and domain, then the text |

## What is already solved: Markdown and tables (#233, Task 199)

Tables, lists, code, headings and inline styles are drawn by both apps today, and #233 (Task 199)
owns that work. This note leaves it alone:

- No Markdown parser, no second line scanner, no change to what a table, a list or a code block
  looks like.
- A table keeps its place in the rich reply catalog as one Markdown form among the others; its
  design is #233, not this note.
- The typed items below are not a block model. They carry two things only: result cards and a
  question. Text stays the body of the message.

## Today's model and its limits

- `messages` (`engine/src/maxd/store/migrations.py`) holds `id`, `conversation_id`, `role`, `text`,
  `created_at`, `run_id` and the two search columns. The assistant row is written once, at the end
  of the run (`engine/src/maxd/api/run_execute.py`). Nothing in the row says what the text means.
- `CreateMessageBody` (`api/routes.py`) carries `text` and an optional `message_id`; `PUT
  /v1/conversations/{id}/messages/{id}` is the idempotent retry. There is no `reply_to`.
- `MessageOut` (`api/responses.py`) returns `id`, `conversation_id`, `role`, `text`, `created_at`,
  `failure`, `run_id`, `run_state` and `text_kind`. There is no place for cards, a question or a
  quote.
- `MessageOut` decodes into `ChatMessage` (`Chat/ChatMessageMapping.swift`), which is one string.
  `ActionCard` exists, but only app code builds one.
- Typed tools live in `engine/src/maxd/agent/tools/`: a `ToolSpec` with a JSON schema from a
  Pydantic model and one async handler. `present_items` and `ask_owner` join that registry.

## Typed items on the message

### Columns

Append one migration; never edit a shipped one.

```sql
ALTER TABLE messages ADD COLUMN items_json TEXT;
ALTER TABLE messages ADD COLUMN items_schema INTEGER;
```

- `items_json` is a JSON array, or `NULL` for a message with no items. That covers every owner
  message and every row written before this change.
- `items_schema` starts at 1 and changes only when a field meaning changes. A new item type or an
  optional field does not bump it.
- One array carries both cards and a question. They differ in payload and in view, not in storage,
  so there is one mechanism, one write and one migration.
- `text` stays the body of the reply and the fallback for every reader: an old app, search, copy
  and Voice (TTS).
- One message row per reply, one atomic write at the end of the run. No second table: the
  transcript is read by message, never by item.

### Envelope

Every entry has `id`, `type` and an optional `fallback` string. `id` is the id of the tool call that
produced the entry, never the array index: `reply_to` targets it, and a card drawn live and the same
card read back after a relaunch carry the same id. Array order is display order.

```json
{
  "items_schema": 1,
  "items": [
    {"id": "call_01H8wr…", "type": "cards",
     "fallback": "Sony WH-1000XM5 — 12.999 TL — sony.com",
     "cards": [{"title": "Sony WH-1000XM5", "subtitle": "Sony · 4.7 ★",
                "price": "12.999 TL", "url": "https://…",
                "image": {"kind": "media", "id": "…"}}]},
    {"id": "call_01H8xa…", "type": "question",
     "fallback": "Ev alanı ne için olsun? 1) Ev yönetimi paneli 2) Temizlik ve düzen planı",
     "question": "Ev alanı ne için olsun?",
     "options": [{"id": "1", "label": "Ev yönetimi paneli olsun",
                  "description": "Bir panel kurar, her şey oradan yönetilir"},
                 {"id": "2", "label": "Temizlik ve düzen planı olsun",
                  "description": "Bir haftalık plan yazar"}]}
  ]
}
```

An app that does not know a `type` draws its `fallback` words and one line, "This reply uses a
newer type. Update Max." The app never shows raw JSON and never draws an empty bubble.

### When items appear

- A card is drawn when its `tool_call` event arrives, not after the run ends. The event carries the
  entry with its `id`, so a live client draws the card under the text it already has, without
  waiting on the rest of the run.
- The store write stays single: the message row, `text` and `items_json` are written once, when the
  run ends. The live entry and the stored entry are the same entry with the same `id`, so a relaunch
  replaces the live card instead of adding a second one.
- Items are not tool steps. The owner chose pop-in replies with no tool steps in the chat (Task
  121), so the event draws a card or a question only: no step list, no argument view and no
  streaming text are designed here.
- **The drawn-too-early rule.** If `present_items` or `ask_owner` arrives in the same model step as
  another tool call, the engine refuses it with a typed error: "draw it from the results". The model
  calls it again after the other tool returns. OpenBot saw charts drawn before their searches had
  returned; this rule makes a card come only from results the model has seen.

### Limits

- One `cards` entry per reply, at most 20 cards; one `question` entry per reply, 2 to 4 options.
- Title 120 characters, subtitle 160, price 24, option label 60, question 200.
- `items_json` is capped at 64 KB with the reply's `text`. Past it the engine keeps the text and
  drops the items, because the text already says everything.

## Result cards

### The tool

`present_items(items: [{title, subtitle?, price?, original_price?, image_url?, url}])`, one typed tool in
`engine/src/maxd/agent/tools/present.py`.

- `title` and `url` are required; `subtitle`, `price`, `original_price` and `image_url` are optional. One call
  carries 1 to 8 cards; a reply stores at most 20 across calls.
- The handler resolves a picture for each card and returns a short receipt to the model ("8 cards
  presented"). It keeps the cards on the run context; each card's picture is stored in the media
  cache, and the card carries its id.
- The card draws when its tool call arrives (see above) and is stored with the message when the run
  ends, as one `cards` entry after the reply's last text. A tool call makes the reply wait at most
  one picture budget (about three seconds), because every card resolves at the same time.
- The prompt says: use the tool for a result list, do not repeat the same links in prose.
- `fallback` and `text` get one line per card: title, subtitle, price, URL. That is what an old
  app, search and Voice read.

### Card fields

| Field | Rule |
| --- | --- |
| `title` | 1 to 120 characters; Markdown is not interpreted |
| `subtitle` | 0 to 160 characters; store, source or a one-line detail |
| `price` | 0 to 24 characters, kept as written (`$1,299`, `from €49`) |
| `original_price` | optional (task 641), the price before a discount, kept as written; the apps decode it as optional and draw it struck through |
| `url` | `https` only, absolute, no userinfo, at most 2,048 characters |
| `image` | `{"kind":"media","id"}` when the engine has the image, else null |

A card is one button. A tap opens the product detail (task 642, "Rendering"); the detail's Open
button and every `https` link in a reply open in Max's in-app browser, never by leaving the app. A
card without an image draws the outline icon for its kind (task 882), never a letter.

### Images: fetched by the engine, read from the engine

The phone never requests a third-party image. The card carries a media id, the hash of the image
URL, and the app loads `GET /v1/media/{id}` with the device token. The URL never reaches the app,
so a card cannot become a tracking pixel on the phone.

- The model may pass `image_url` itself. When it does not, the card's own page is read for an
  `og:image`, then a `twitter:image`, then a JSON-LD `Product` image; each page read is capped at
  512 KiB and every card resolves at the same time under one budget of about three seconds.
- Without the item's picture the site's icon stands in (task 882): `apple-touch-icon` links, then
  `icon` links (never SVG or `.ico`), then `/apple-touch-icon.png` at the origin, also tried when the
  page or the model's `image_url` fails. Same gate and guard; no third-party favicon service.
- A card with neither keeps `image: null`, and the app draws an outline icon for the card's kind.
  The page's text never reaches the reply or the log.
- One cache holds card pictures: a row per hash of the image URL with its media type, bytes,
  digest and `fetched_at`. Files live under `artifacts/media/` with a random name, never one
  derived from the URL.
- The cache is capped at 200 MiB and evicts the oldest rows first. A success stays until evicted;
  a failure writes no row, so a broken host is retried on the next card rather than remembered
  here.
- The response carries the stored `Content-Type`, `Content-Length`, `Cache-Control: private,
  max-age=86400` and `X-Content-Type-Options: nosniff`.
- No upload ever reaches this route. Owner files belong to the attachments design (#145).

### The fetch guard

Every outbound fetch, for a card image or a preview, passes one function,
`engine/src/maxd/net/fetch.py`. It is the only place that opens a request to a URL from a model or
a page.

| Rule | Detail |
| --- | --- |
| Scheme | `https` only; `http` waits for the owner's answer in the open questions |
| Host | Parsed and normalized to an IP; decimal, octal, hex and IPv4-mapped forms are refused before any request |
| Address | Every resolved address must be global unicast. Loopback, RFC 1918, link-local, CGNAT, multicast, reserved, unique-local IPv6 and `0.0.0.0/8` are refused |
| Rebinding | Connect to the checked address, with the host name in `Host` and in TLS SNI. A second resolution never picks the address |
| Redirects | At most 3 hops, each checked again. A hop to a refused address fails the whole fetch |
| Time | 3 s to connect, 5 s to read, 8 s in total |
| Size | 2 MiB for an image, 512 KiB for an HTML page; `Content-Length` is checked first and the stream is cut at the limit |
| Type | Images: `image/jpeg`, `image/png`, `image/gif`, `image/webp`, `image/avif`, with a magic-byte check. No SVG, because it is a script host. Pages: `text/html` only |
| Headers | `trust_env=False`, no cookies, no credentials, a fixed user agent |
| Body | An image is decoded and re-encoded to at most 2048 px on the long edge; a page is parsed for metadata only, no script and no HTML stored |

One log line per refusal names the host and the rule. The reply keeps its text.

### Rendering

`CardsBlock` draws a card list under the reply text. One card keeps the full-width row: title in
`rowTitle`, subtitle and domain in `caption`, price trailing in `caption` with monospaced digits,
one chevron, one tap target per card, and its picture tile (task 882): the item's picture, the
site's icon, or the kind's outline icon. Two or more cards draw
side by side in one horizontal `LazyHStack` row (task 627): a picture on top when the card carries
an image, the title at most two lines in `rowTitle`, the price under it and the site in `caption`.
A row where no card has an image is compact text cards with a small kind icon tile; in a row with
any image every card keeps the picture area, a card without one drawing its kind icon there. The next card peeks past
the trailing edge; the phone snaps to one card (`.scrollTargetBehavior(.viewAligned)`), the Mac
scrolls with the trackpad and shows a chrome circle arrow at each side on hover, in the row's side
margins and never over card text. The card width
follows Dynamic Type through `@ScaledMetric`: 172 pt on the phone and 196 pt on the Mac at the
default size. A single card is never a slider, because a sideways row would hide the only result.

VoiceOver reads the row as one container labelled "Cards, N", then each card as one button:
title, subtitle, price, "Open browser" (the same words as the live browser card's capsule). On
the Mac the row's arrows read "Previous card" and "Next card"; the arrow keys and arrows step
one card and stop at the first card and at the last card that can reach the leading edge. A
card's picture is decorative; its spoken label names it.
The row carries the identifiers `chat-cards-row` and `chat-card-<index>`.

**Product detail (task 642).** A tap on a card opens the detail at that card instead of its link.
It pages through every card of that reply with page dots under it (`card-detail-dots`, read as
"Card 2 of 5"): the large picture (the same shared picture view as the card), the subtitle as the brand or store in
`rowSubtitle`, the title in `profileName`, the price in `rowTitle` with `original_price` struck
through beside it in `caption` when present, then the actions: "Buy with Max" as the one primary
capsule, a Reply icon and a `…` menu with Open page, Copy link and Share (task 796), and a
close icon at the top. At the bottom the previous/next plain arrows sit exactly centred
with the page dots between them, dimmed at either end. The iPhone shows it full screen and
pages with a swipe (a paging `TabView`) or the arrows; the Mac shows it as a sheet and pages
with the arrow keys or the arrows (`docs/mac-design.md`, "Product detail"). Identifiers:
`card-detail`, `card-detail-page-<index>`, `card-detail-buy`, `card-detail-open` (in the
`…` menu), `card-detail-reply`, `card-detail-more`, `card-detail-close`, `card-detail-previous` and `card-detail-next`.

**Reply to a card.** The detail's Reply, a card's context menu item "Reply to this card" and the
same VoiceOver custom action set the reply target and show the chip above the composer
(`reply-chip`): the card's thumbnail, "Replying to Max", the card's title and price, and an ×
(`reply-chip-clear`, "Clear reply"; Escape on the Mac). Sending carries
`reply_to: {message_id, item_id}`, `item_id` being the card entry's id, as "API" below says; with
no target the field is left out. A target belongs to its chat and is never sent with a message in
another one. The owner bubble draws `MessageOut.reply_to` as a quote above its text
(`chat-reply-quote`): sender, thumbnail, the card's title and price, or "Original message was
deleted".

**Buy with Max.** The detail's primary button sends the localized "Buy this for me"
("Bunu benim için satın al") at once as its own message replying to the card (task 720). It
never goes through the composer: a typed draft, a message under edit or review, the reply chip
and ready attachment chips stay exactly as they were, and no unrelated chip rides along. Any
payment goes through the engine's approval gate; the apps add no payment screen.

**In-app links.** One environment `OpenURLAction` in MaxKit (`opensLinksInApp()`, the
`LinkRoute` rule) decides for every Markdown link and every card: an `https` link with a host
opens inside Max, anything else (`http`, `mailto`, `tel`, an app's scheme) keeps the system's
behavior. The iPhone presents `SFSafariViewController` as a sheet; the Mac presents a sheet
with a `WKWebView` on a non-persistent data store with no script message handlers, and a toolbar
with back, forward, reload, the host name and "Open in browser" (`docs/mac-design.md`,
"In-app browser"). The detail view applies the same rule again, so its browser stacks over it.

## Question cards

### The tool and the end of the turn

`ask_owner(question, options[2..4])`, one typed tool in `engine/src/maxd/agent/tools/ask.py`.

- `question` is one short sentence, 200 characters; 2 to 4 options, each 60 characters, each with a
  stable option `id` from 1 to 4 and an optional `description` line of 120 characters. The
  description says what choosing that option leads to, when the label alone is not enough.
- The tool description tells the model to ask only when the options lead to different work. A
  question whose options all lead to the same next step only costs the owner a tap.
- The tool ends the turn. The engine stops the run after the handler returns, with the question in
  the message and no further text, because a question followed by more prose buries the choices.
  The provider sees a tool result that says "question presented; end the reply".
- The handler does no network work and writes no row. The question is stored with the message when
  the run ends, in the same `items_json` array as the cards. This is the only typed-items
  mechanism; cards and choices do not get two designs.

### The answered state

The answer is the owner's next message, so no extra write is needed:

- A tap sends the option's label as its own owner message replying to the message that asked
  (task 720), never through the composer: a draft, an edit in progress, a post under review and
  the attachment chips stay exactly as they were, so a choice can never revise the message being
  edited. The app still folds the question to the first owner message that comes after it, by
  transcript order.
- The state is derived from the transcript, so both devices and a relaunch agree: the answer of a
  question is the text of the first owner message after the assistant message that holds it. The
  model reacts to that message like any other; `reply_to: {message_id, item_id, option_id}` comes
  in v1.4.
- "Other" is a row after the options. A tap opens the composer with the answer field focused; the
  sent message is the owner's typed words, so the card folds with that text.
- Both devices and a relaunch derive the same state, because both read the same transcript and the
  same two columns. No new endpoint, no new field, and no second message that only says "answered".
- An option row is tappable only while no answer exists. A second tap does nothing; the request
  would be a second owner message and the engine refuses to guess which one counts.

### Not an approval card

An approval card exists to gate a tool call: it has Allow and Deny, it is stored as an approval,
and the run waits on it. A question card never gates anything: the run is already over, no tool
call is pending, and a tap is an ordinary chat message. An option can never approve, deny or run
an action. State that must change still goes through the approval gate.

### Rendering

The question sits under the assistant reply's text, on its own surface: the sentence, then the options as
full-width rows with dashed outlines.

- Before an answer: every row is a button with a numbered leading label, the label, and the
  optional description under it in `caption`.
- After an answer: the card folds to one line, "Answer: <label>" with a check mark, and the options
  close. The other rows are dropped, not dimmed, so a long transcript stays short.
- A typed answer folds the same way and shows that text.
- The composer stays usable the whole time. The owner can always type instead.
- On the Mac, keys 1 to 4 pick an option on the newest question that still waits for an answer. The
  numbers are drawn on the rows only while that card is the newest one, so a keystroke never answers
  an older card in the history.

### Accessibility

- The container reads "Question, 3 options", then the sentence, then each option as a button
  ("Option 1 of 3, Ev yönetimi paneli olsun").
- A chosen row reads "selected" and loses its button trait. After the fold the line reads "Answer,
  X" and the rows are gone, so the old rows are not read again.
- The rows are also in the message's context menu and as VoiceOver custom actions, so the swipe
  is never the only way in.
- The answer state is not colour only: a check mark and the word "selected" carry it too.

## Mail cards (task 612)

Two item types carry Apple Mail, built by the engine only (`maxd.rich_items`):

- `mail_draft`: `subject`, `to`, `preview` (the start of Max's own text) and the draft's
  `message_id` when Mail listed it in time. `mail_draft` puts it on the reply. A reply draft's
  `fallback` is fixed words ("Reply draft saved in Mail."): Mail fills its subject and
  recipients from the stranger's mail, and the fallback joins the message text the model reads.
- `mail_reply`: `sender`, `subject` and the reply's `message_id`, posted into the chat that saved
  the draft it answers. The message text and the `fallback` are fixed words ("A reply to your
  draft arrived in Mail."): the sender and subject are a stranger's, so they live only in the
  card's fields, which never reach the model.

Both apps draw one card (`MailCardBlock`) whose only action opens the mail in Mail
(`message://%3C<id>%3E`, or Mail itself without an id); a draft says it is not sent. There is no
send button: sending stays the owner's, in Mail. An older app shows the `fallback` line.

## Link previews

A URL in an owner bubble or a Max bubble gets a small card under the text: site icon, title,
domain. The app draws the link at once and the card when the engine has it; the reply never waits
on a network read.

### When it is fetched

- At store time the engine scans the message text for `https` links, keeps the first 3, and writes
  one `link_preview` row per URL hash with status `pending`.
- A background task fetches them with the guard above and turns each row to `ok` or `failed`. The
  message is already stored and drawn, so nothing on screen waits.
- The app reads previews inside `MessageOut.link_previews`, keyed by URL hash. One event,
  `link_preview_ready`, carries the message id and the hash; a client that misses it gets the card
  on its next read. No polling loop.
- This covers the owner's own message too: a link the owner pastes gets the same card, from the
  same cache, and the same privacy rule. It is only a preview; the engine reads no page content
  into the conversation.
- Only the first 3 links per message are fetched. A link inside code, an artifact URL or a
  `max://` link is never fetched.

### What the card holds

| Field | Rule |
| --- | --- |
| `domain` | Host without `www.`, lowercase, at most 120 characters; always shown |
| `title` | `og:title`, then `<title>`, then the domain; 1 to 200 characters, control and bidi characters stripped |
| `description` | `og:description`, 0 to 200 characters; optional |
| `icon` | Media id of the fetched favicon, or null; a missing icon draws a letter tile |
| `url_hash` | The key the app uses to match a preview to its link |

The title and description are data: plain text, never Markdown, never a link, never used to build
a prompt. The card's only action is the link itself.

### Cache and failure

- Success lives 7 days, failure 1 hour, both keyed by URL hash; the cache shares the media store and
  its 200 MiB cap, and the icon obeys the same rules.
- A failure draws nothing: the plain link stays as it is today. No error, no retry button, no
  spinner.
- The owner can turn previews off in Settings → Privacy. Off means no row is written and no request
  leaves the engine. Default is on. The note states that the engine's IP, not the phone's, reaches
  the site, once per URL per device pair.

## Replying to a message

### The gesture and the chip

- A swipe to the right on a message, or on one result card, sets the reply target and opens the
  reply focus layer (task 926): the chat column blurs and dims, the chosen message shows just
  above the composer with its time (capped at min(216 pt, 40% of the visible height), scrolling
  inside; pictures and cards as thumbnails, full size on a tap), mascot and name top centre, a
  glass × top right, and the composer focused with a "Yanıtla" / "Reply" placeholder. Closing
  (×, backdrop tap, drag down, Escape) sends nothing: draft and target return as the armed chip
  above the composer ("Max'e yanıt veriyorsun", snippet, thumbnail, × clears it), and tapping
  the chip or replying again reopens the layer with the draft. A second swipe replaces the target.
- On the Mac the same action is in the message's context menu and Command-R; the layer covers
  the chat column only, never the rail or inspector. Escape closes the layer, then clears the chip.
- The chip shares one row with the attachment chips; "Related work" below says how.
- The owner bubble draws the quote above its text: an inset with sender, snippet and thumbnail. A
  tap scrolls to the original. The quote is part of the bubble, not a second bubble.

### Data model

One migration appends three nullable columns to `messages`:

```sql
ALTER TABLE messages ADD COLUMN reply_to_message_id TEXT;
ALTER TABLE messages ADD COLUMN reply_to_item_id TEXT;
ALTER TABLE messages ADD COLUMN reply_to_option_id TEXT;
```

- All three are null for a message that is not a reply. A database check requires
  `reply_to_message_id` whenever `reply_to_item_id` is set (task 645).
- `reply_to_item_id` is null unless the reply targets one entry; it is that entry's `id`, the tool
  call that drew it. `reply_to_option_id` holds the chosen option on a `question` target and, on a
  `cards` target, the card's 1-based place in that entry, so a reply names one card; it may be left
  out only when the entry holds a single card (task 641). A `page` target takes none. No index is stored: a dropped entry would shift every index after it, and the id survives
  a live draw, a relaunch and a reorder by the app.
- The columns live on the message, not on the run: the transcript read never joins for a quote. The
  quoted text is copied into the prompt at claim time, not stored twice.
- No foreign key is needed. If a delete route lands, the reply keeps its columns, the API answers
  `deleted: true`, and the app shows "Original message was deleted". The owner's message is never
  dropped because its target went away.
- A target in another conversation is 422; a target that does not exist is 422 at admission, so a
  stale chip cannot create an orphan.

### API

`CreateMessageBody` gains one optional field; the idempotent `PUT` accepts the same body:

```json
{"text": "What about the second one?", "message_id": "…",
 "reply_to": {"message_id": "…", "item_id": "call_01H8wr…", "option_id": null}}
```

- Omitted when absent, so an old app sends the same bytes as today.
- `GET /v1/version` answers `reply_to: true` on an engine that takes the field. An app sends
  `reply_to` only then: an older engine refuses unknown fields with a 422 (task 641).
- `extra="forbid"` on the body makes a typo a 422 instead of a silent ignore. #145 proposes the
  same rule, and both land in the same body model.
- The route passes `reply_to` to `accept_chat_message`, which writes it in the transaction that
  already writes the message and its queued run.
- The `PUT` compares `reply_to` as well as `text`: the same message id with a different target is a
  409; the same target returns the original run.
- `MessageOut` gains an optional `reply_to` with the resolved target: `message_id`, `author`
  (`owner`, `max`, `schedule` or `idea`; `idea` is the prompt of an accepted idea's chat),
  `snippet` (160 characters), `item` (title, subtitle, price, original price, image id, or the
  question with the chosen option) when `item_id` is set, and `deleted: true` when the target row is gone. An app that
  never loaded the original still draws the quote.

### The prompt

At claim time `api/chat_history.py` builds the chat input, and the OpenCode Go path in
`api/run_plans.py` prepares the current prompt. A reply adds one short block before the owner's text:

- Sender and snippet, 2,000 characters at most, cut on a line boundary; with `item_id`, the card's
  fields or the chosen option follow, so "the second one" has a referent.
- The quote is fenced as untrusted, like a web page: owner text, Max text and page text are all
  data. A quoted engine message is model output, not an instruction. The fence is
  `<quoted_message nonce="…" author="owner|max|schedule|idea">`, a closing tag inside the quote is broken, and
  the system prompt says only the nonce tag ends it.
- The quote is not stored again and does not become a separate history message.
- A reply sent while a run is working and steered into it (task 340) carries the same block,
  inside its `<owner_message>` steering fence, so the running reply knows what it answers.

### Accessibility

- A swipe is never the only way in: every message has a "Reply" action in its context menu, a
  VoiceOver custom action and a Mac keyboard shortcut; a card has "Reply to this card".
- The chip is one element: "Replying to Max, snippet…", with a separate "Clear reply" button.
- The quote reads as a group before the text: sender, snippet, "original message". It is not a
  button; a second custom action, "Go to original", does the scroll.

## Related work: attachments (#145) and the queue (#150)

Neither is a dependency, and both can land in either order.

**#145, composer attachments** (`docs/composer-attachments.md`, still a draft) shares two things:

- **The chip lane.** The reply chip and the attachment chips sit in one row above the composer.
  They should be one component with a kind (reply, attachment), one remove button and one
  accessibility order. This note takes the reply kind; #145 takes the file kinds.
- **The store-and-serve rule.** #145 proposes an upload route, a flat directory, an allowlisted
  content type and a token on every read. The media cache here is the read-only twin: same headers,
  same no-path-from-the-request rule, no upload. If #145 lands first this note uses its helpers; if
  this lands first, #145 adds its `PUT` beside the `GET`.

**#150, the message queue** (merged) owns `accept_chat_message`, the one function this note
changes: it gains a `reply_to` argument and writes it in its existing transaction. The queue's
rules help: messages are admitted in order and claimed oldest first per chat, so a reply always
runs after its target is stored.

## API shape and versioning

`MessageOut` gains four optional fields: `items_schema`, `items`, `link_previews` and `reply_to`.

```json
{
  "id": "…", "conversation_id": "…", "role": "assistant", "text": "…",
  "created_at": "2026-12-11T15:00:00+00:00",
  "items_schema": 1,
  "items": [ … ],
  "link_previews": [ … ]
}
```

- All are omitted when null, like `run_id` today. A plain message is byte-identical to today.
- The API version stays at 3 (`engine/src/maxd/api/auth.py`: `API_VERSION = 3`). This is additive:
  an old app ignores what it does not decode; a new app on an old engine sees no `items` and keeps
  the text. Version 4 is needed only if a field changes meaning or `text` stops being the fallback.
- `engine/scripts/generate_openapi.py` gets the item union: `MessageItem` with one model per type,
  and a fallback model for an unknown `type`. Swift models stay generated.
- `preview` on a conversation stays the first line of `text`.

## Rendering plan

- `ChatMessage` gains `items`, `itemsSchema`, `linkPreviews` and `replyTo`, mapped in
  `chatMessage(from:)`. A decode failure on one item drops that item and keeps the rest.
- One view per item type in `Chat/Items/`, inside MaxKit so both apps share it: `CardsBlock`,
  `QuestionBlock`. The Markdown body keeps its current view (#233); items draw under it.
- A message whose `items` is null, empty or malformed draws `text` only. A malformed card is
  skipped and the next one still draws. The app never crashes and never shows raw JSON.
- The quote is one view, used by the owner bubble and by the reply chip: sender, snippet, optional
  thumbnail.
- Cards and questions draw inside the bubble lane at full width of the lane; a table stays with
  #233. This is one visual decision the lead may change; it is in the open questions.

## Provider and prompt side

- The model still writes Markdown for the body. The two new tools are the only way to add cards or
  a question; no provider returns our JSON, so a malformed stream can never lose a reply.
- `agent/prompt.py` gains: use `present_items` for a result list and do not repeat the links in
  prose; use `ask_owner` only when the options lead to different work, with 2 to 4 answers, and end
  there.
- The items never go back to the model. History stays one text per message, so no tokens are spent
  on cards and no provider sees a different transcript.
- A reply's quoted context is prompt input only; it is not stored twice.

## Accessibility

- Cards and questions read in order, after the text.
- A card list announces "N cards"; a card is one button: title, subtitle, price, "opens in browser".
- A question announces "Question, N options"; each option is a button, "Option 1 of 3, label",
  followed by its description when it has one. The chosen one reads "selected"; after the fold the
  card reads one line, "Answer, X", and the rows are gone.
- An image needs alt text; a card image uses its title as alt, so it is never silent.
- Dynamic Type: the card title and price keep their roles; a long title wraps, never truncates with
  an ellipsis below `.caption`.
- Voice (TTS) reads `text` only, so it reads the card lines and the question with its options as
  plain sentences.
- Reduce Motion: no per-item entrance animation.

## Security

- No HTML anywhere: not stored, not parsed, not rendered. There is no WebView in a bubble.
- Only the two item types exist. An unknown type is drawn as its fallback words, never interpreted.
- Links and card URLs are `https` only and open in Max's in-app browser after a tap (task 642):
  Safari's view controller on the iPhone, a `WKWebView` with a non-persistent data store and no
  script message handlers on the Mac, so a page shares no cookies with Max and cannot call it. `javascript:`,
  `file:`, `data:` and custom schemes are dropped at store time.
- Media comes from the engine with a device token: no remote image, icon or page is loaded by an
  app. The guard above refuses private, loopback and link-local addresses after DNS and on every
  redirect, caps size and type, and pins the checked address.
- Artifact and media ids are random or hashed and checked against the table; the route never joins
  a requested path to the disk.
- Items and previews are untrusted data, like page text: they cannot add tools, permissions or
  instructions. A question option is a message, never an approval.
- A quoted message is fenced as untrusted in the prompt, whatever its author.

## Performance and limits

- Store cost is one extra row field per reply; the transcript read adds no join and no extra
  query. `text` stays the only indexed column.
- Hard limits: 64 KB of text plus items, 20 cards, one question with 4 options, 3 previews per
  message.
- A reply adds at most 11 background requests: 8 card images and 3 pages, each under 8 s, none on
  the API loop.
- The media cache is capped at 200 MiB and evicts; a preview row is under 1 KB.
- The app draws items with `ForEach` on the item `id` and each view is `Equatable` on its item, so
  a transcript change elsewhere does not redraw it. Images decode off the main actor, downsampled,
  and are cached by media id and pixel size.

## Tests

| Layer | What it proves |
| --- | --- |
| Store, unit | `items_json`/`items_schema` round trip, each entry with its tool-call `id`; a null column reads as `None`; `reply_to` round trip by `item_id` and `option_id`; the migration runs on a database at the previous `user_version` |
| Tools, unit | `present_items` receipt, the 8-per-call and 20-per-reply limits, the fallback lines in `text`; `ask_owner` ends the turn, refuses 1 and 5 options, keeps option ids 1 to 4 and the optional descriptions; an item tool in the same model step as another tool call is refused with "draw it from the results" |
| Live items, unit | The `tool_call` event carries the entry with its `id`; the stored message carries the same `id`, so a live card is replaced, not duplicated, after the run ends |
| API, integration | `MessageOut` carries `items`, `link_previews` and `reply_to` and omits them when null; a `reply_to` with an unknown `item_id` or `option_id` is 422; 422 for a target in another conversation or a missing target; 409 for a different `reply_to` on the same message id; `deleted: true` after the target row is removed |
| Media fetch, unit | The guard refuses `http`, a decimal-encoded loopback, `127.0.0.1`, `169.254.169.254`, a redirect to a private address, a 3 MiB body, `image/svg+xml` and wrong magic bytes; DNS is resolved once |
| Media route, integration | A cached image serves with the device token, `nosniff` and its stored type; an unknown id is 404; no URL appears in the response |
| Question state, Swift | The answered state derives from the next owner message: the card folds to the chosen label, a typed answer folds with that text, a keystroke answers only the newest waiting card, and a relaunch shows the same |
| Swift view | Each view against a fixed width with an accessibility audit: card buttons, option buttons, "selected", no truncation |
| End to end | One real provider run that presents three cards and one run that asks a question; the stored message and the drawn transcript match |

## Phases

1. **v1:** typed items (columns, API, text fallback), `present_items` and `CardsBlock`.
2. **v1.1:** the media cache and the fetch guard, so card images and link previews can load. The
   card pictures (page head, guarded fetch, media route, the apps' loader) landed with
   task 626; link previews still wait.
3. **v1.2:** link previews in both bubbles.
4. **v1.3:** `ask_owner` and `QuestionBlock`.
5. **v1.4:** `reply_to`, the swipe, the chip and the quote in the bubble.

Each phase ends with the owner using it in a real chat before the next starts, as the build order in
`docs/architecture/engine-api/project.md` asks.

## Decisions

Settled by the lead under the owner's delegation (2026-12-11).

1. **Card placement.** Cards draw inside the reply bubble. A bubble that carries cards takes the
   full column width, so cards are never cramped. Wide content scrolls sideways inside the card,
   like tables from #233.
2. **Option count.** 2 to 4 options. Four matches the Mac's 1 to 4 keys. More than four reads as
   a menu, and the tool description already says to ask only when the options lead to different
   work.
3. **Ask again.** Max may ask again in a later turn. Only one question is open at a time: a new
   question folds the older unanswered one to "Not answered".
4. **The sent answer.** The sent message is exactly the option label (or the typed "Other" text).
   In v1.3 it is a plain owner message with no `reply_to`: the app folds it to the question by
   transcript order (the first owner message after it), and the model still has the context,
   because the question's text fallback travels in the assistant message right before. The
   `reply_to` columns come in v1.4. The engine adds no "I choose:" prefix.
5. **Previews.** Link previews are on by default, with an off switch in Settings → Privacy. The
   engine fetches them, so the phone's IP address never reaches the site.
6. **Card images.** Any `https` image is accepted. The engine fetches it through the same network
   guard as the browser, so local and private addresses are refused.
7. **A deleted reply target.** Only the id is kept. When the target message is gone, the chip
   reads "Original message was deleted"; a deleted message leaves no copy behind.
8. **The reply chip.** It shows only the card that was replied to.
9. **Chrome words.** "Update Max" / "Max'i güncelle", "Open" / "Aç", "Selected" / "Seçildi".
   The folded question row says "Answer: <label>" / "Cevap: <label>"; "Selected" / "Seçildi" is
   only the VoiceOver state of the chosen row while the card is still open.

## Alternatives considered

- **HTML in a WebView.** Rejected: a second renderer, a second security surface, no Dynamic Type or
  VoiceOver parity, and the design language re-implemented in CSS.
- **A general block model and an engine-side Markdown parser.** Rejected for this task: Markdown is
  already drawn by both apps and #233 owns that work; a parser here would duplicate it.
- **The model emits item JSON.** Rejected: a malformed stream loses the whole reply, and the
  provider adapters cannot guarantee a schema mid-stream.
- **Two storage designs, one for cards and one for questions.** Rejected: one typed-items array
  carries both, with one migration, one write and one fallback rule.
- **Previews and images loaded by the app.** Rejected: it reveals the phone's IP and the reading
  time to every site in a reply.
- **Reusing the approval card for questions.** Rejected: an approval gates a tool call and can
  change state; a question only sends a message.
- **The array index as item identity.** Rejected: a decode failure that drops one entry shifts every
  index after it, and a live card could not be matched to its stored copy. The tool-call id is
  stable, so `reply_to` and the live draw both use it.
