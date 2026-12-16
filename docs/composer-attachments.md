# Composer attachments: photos, videos, camera and files

Status: design note for Task #130, approved with changes by two independent reviews and updated with the
owner's decisions of 2026-12-11 (strip location data, 5 files, 20 MB). The engine half is built (task 248):
the storage, the three routes, the claim inside the message transaction, the sweep and the model input
described below are in `engine/`. The apps half is built in task 574 patch A (composer `plus` menu, chips,
upload on pick, image and file bubbles, the full-screen viewer with save and share). Video is built in
patch B: library, file, drop and paste picking by owned file copy (never bytes in memory), poster chips,
the inline bubble player with a full-screen player and share; the camera stays photo-only. The note's
one camera question is decided at the end.

## What

The chat composer gains real attachments: a photo from the library, a photo from the camera, and a file
such as a PDF. Max reads the file and answers about it in the same run. The composer's `plus` shows only
while the engine lists the `attachments` feature, so engine, MaxKit and both apps ship together (#126).

## Flow

1. **Pick.** `plus` is a menu: "Take a photo", "Choose a photo or video", "Choose a file" on iOS;
   "Choose a file" on the Mac, which also takes a drop or a paste on the composer. A picked video is
   copied to a temporary file the app owns and handed to the session by URL, never read into memory.
2. **Upload on pick.** The upload starts as soon as the item is picked. Above the field, an image or a
   video poster becomes a square tile (88 pt on the iPhone, 96 pt on the Mac, 16 pt continuous corners,
   hairline border, aspect-fill crop; task 803) with a 24 pt dark close circle at its top-right corner
   and a thin upload bar along its bottom; a tap opens the preview large. Any other file is one line
   under the tiles: outline glyph, middle-truncated name, size, small remove button. On failure the
   tile or line shows its error and "Try again". While Max is replying, the send circle shows the
   `list-ordered` queue glyph ("Add to queue" / "Sıraya ekle") instead of the arrow; sending then
   queues behind the reply exactly as before, and the arrow returns when idle.
3. **Send.** Send is enabled when the text is not empty **or** at least one chip is ready, and every chip
   must be ready. Text with attachments may be empty; no sentence is added to it.
4. **Post.** The message is created with the uploaded ids together with its text, in one call. The bubble
   appears when the message is posted, the same moment `ChatSession.send` already shows an owner bubble.
5. **Failure.** A failed upload keeps its chip and the text in the field. Both come back, so nothing is
   lost. A failed message post behaves like a failed text send today.
6. **Cancel.** The remove button on a chip cancels a running upload and calls `DELETE` for a finished one.
   No message is created.

A message is created only when every attachment is stored: a run without its file would answer about
nothing. An unknown, claimed or other-conversation id fails with `422` and starts no run.

## Client UI

### iOS

- `Composer.onAttach` becomes a menu; `Composer` keeps its `plus` button and shows the same chips.
- "Choose a photo or video" uses `PhotosPicker` matching images and videos, out of process, so no photo
  library permission or usage string; a video arrives as an owned file copy. The camera stays photo-only:
  recording would need a microphone usage string and duration and quality caps.
  "A file" uses `.fileImporter`; the returned security-scoped URL needs
  `startAccessingSecurityScopedResource()` around the read. The camera needs a camera usage string, which
  `apps/project.yml:46` already has for pairing: reword it to cover both uses rather than add a second one.
- Tiles sit in one horizontally scrolling row above the field, inside the composer capsule, with the
  file lines under them. The close circle's hit target is at least 44 pt.
- A sent photo shows as a tile fitted to a 160 pt square above the text bubble (task 903);
  the bubble shows a 160 pt video poster, or a file card with
  glyph, name and size. A tap opens the viewer for an image, plays a video inline (its expand control
  opens the full-screen player with share), and for a file offers share and open in Files. Only one
  inline video plays at a time; leaving the bubble pauses it and deletes its temporary file.

### Mac

- `plus` opens a menu with "Choose a file"; `.fileImporter` shows the open panel with the allowed types.
  Drag from Finder and a pasted file URL or image data take the same path.
- Tiles and file lines sit above the field as on iOS. The close circle shows fully on hover or focus
  with a pointer cursor, and Delete removes the focused attachment; drag-and-drop and paste land in
  the same tiles and lines.
- Sent photos show as tiles fitted to 160 pt squares above the bubble (task 903);
  the bubble shows a 240 pt video (it expands to a sheet player
  with share), or a file row that a click opens in its default app through `NSWorkspace`. No 44 pt
  circles on the Mac; chips use standard control sizes, per `docs/design/macos.md`.

### Both

- `ComposerSendRule` grows an attachments count: `canSend(text, readyAttachments:)` is true when the text
  is not blank or at least one attachment is ready, and false while any chip is uploading or failed.
- The composer stays usable during an upload. Removing a chip cancels or deletes the pending upload.
- Read-only mode (engine lost) disables the composer as today; chips stay visible.

## Limits

The owner set 5 files and 20 MB; the rest follows from the spike and the existing intake.

| Limit | Value |
|---|---|
| Attachments per message | 5 |
| Image longest edge after conversion | 2048 px |
| Image size after conversion | 5 MiB each |
| PDF size | 20 MiB each, at most 100 pages |
| Total per message before encoding | 20 MiB of stored non-video files and at most 100 PDF pages together; videos total apart, at most 200 MiB together |
| Image types | JPEG, PNG, HEIC, converted to JPEG on the client |
| Video types | MP4 and MOV, decided by the `ftyp` major brand, never the name; uploaded from an owned file copy, never loaded into memory |
| Video size | 200 MiB each, no duration limit, published as `video_max_bytes` with `video_media_types` |
| Text types | plain text, Markdown, CSV, JSON: valid UTF-8 and an allow-listed extension |
| Everything else | rejected with "This file type is not supported." |

- The engine publishes these limits in `GET /v1/version` as `attachment_limits`, beside the `attachments`
  feature, built from `engine/src/maxd/attachments/limits.py`. The apps read them from there.
- The per-message totals are checked when the message is sent, before anything is stored, and again in the
  claim transaction. Over a total answers `413` with `attachment_message_too_large` (`limit_bytes`, `bytes`)
  or `attachment_message_too_many_pages` (`limit_pages`, `pages`).
- Images are re-encoded to a 2048 px longest edge, and EXIF and GPS are stripped on the client and again
  in the engine: a photo never carries the owner's location into a prompt. The engine's strip is a
  whitelist: it keeps only the segments that describe the pixels and drops everything after the image's
  end. EXIF orientation goes with it, so the client bakes the rotation into the pixels.
- Text files go in as fenced untrusted text for every provider, never as bytes.
- A video's bytes go to no provider: the prompt carries a fenced stub naming it and saying Max cannot
  watch videos, so a video message runs on every provider and is never refused for its kind. That is
  why videos total apart from the 20 MiB a run sends — the total bounds provider input, and a video is
  not provider input. The published `max_message_bytes` stays the non-video total; `video_max_bytes`
  and `video_media_types` are published beside it. A video's width and height are null: the engine
  reads no dimensions from it.
- Video sniffing is `ftyp`-only, by decision: the first box and its major brand decide the type, and
  nothing past it is validated — not the `moov` box, not the media data. A file that leads with a known
  brand is stored as a video even when no player could play the rest; the bubble's player then fails on
  that file alone. Parsing the container to refuse such files would add a media parser to the engine
  for a check the apps' players already make when it matters.
- Location in a video is stripped on the client, not in the engine: the app exports the clip with its
  metadata dropped, checks the export for location metadata and refuses to upload one that kept it.
  The engine stores a video's bytes exactly as received and neither strips nor inspects their
  metadata, so it never knowingly stores a location — but the guarantee is the client's, and a client
  that skipped the strip could upload a location-bearing video the engine would store unknowingly.
  Images differ: the engine strips those itself, as above.
- The client checks size and count before upload; the engine checks again and is the authority. `413`
  carries the real limit, `507` means the disk quota, `429` the rate limit.

## Data: engine upload

Additive routes; the API version does not change.

```text
PUT    /v1/attachments/<client-uuid4>   raw bytes, Content-Type, X-Max-Filename
  201 on create, 200 on a repeat of the same id and body, 409 when the id exists with other bytes
GET    /v1/attachments/<id>             the bytes with their stored type, X-Content-Type-Options: nosniff
DELETE /v1/attachments/<id>             an upload no message claims; 409 once a message claims it
```

- The client picks the id (uuid4), so a retry after a lost response is idempotent. The shape follows the
  reports intake (`PUT /v1/reports/{id}`: 201 created, 200 repeat, 409 conflict, 429 rate limit).
- The body is streamed to a temporary file in the same directory, hashed while streaming, then renamed
  into place. The engine counts the streamed bytes and never trusts `Content-Length`. A video is never
  held whole in memory on either route: it is sniffed from its first bytes, its size checked against
  the streamed count (as is every other kind's, so an oversized photo or PDF is refused by its own
  limit without being read), renamed into place, and streamed back on `GET` with a content length and
  `Range` support. Only a kind whose limit bounds it — image, PDF, text — is read into memory, for
  the metadata strip, the page count and the text decode.
- A total disk quota answers `507`, a per-device upload rate answers `429`, and a timer sweeps unclaimed
  uploads, not only at startup.
- Files are stored flat as `attachments/<attachment_id>`; no path is ever built from a request field.
- The original name goes in RFC 8187 / percent-encoded form, length-capped, with control and bidi
  characters stripped, and it is escaped again before it reaches a prompt.
- The message call gains one optional field and keeps the old body valid:

```json
POST /v1/conversations/{id}/messages
{"text": "What is in this photo?", "attachment_ids": ["<uuid>"]}
```

  `text` may be empty when `attachment_ids` is present. At most 5 ids, each an upload of that conversation
  that no message has claimed. `CreateMessageBody` gets `extra="forbid"`, so an engine that does not know
  `attachment_ids` fails loudly instead of answering without the file.
- Message responses gain `attachments: [{"id","kind","name","byte_size","width","height"}]`, empty when
  there are none. Additive, so an app that does not know the field ignores it.

### Claiming

Claiming the attachments and inserting the message happen in one SQLite transaction. One row per
attachment: id, conversation id, message id (null until claimed), kind, original name, byte size, sha256,
width, height, created_at. A migration adds the table; no existing table changes shape.

The sweep and `DELETE` are conditional on `message_id IS NULL`, and the file is unlinked after the row.
`DELETE` of a claimed attachment answers `409`.

## Storage, retention and access

- `attachments/` under the data directory, mode `0700`, each file `0600`, the same shape as `reports/`.
- **No backup:** the directory is excluded from Time Machine, as `reports/` is, so attachments exist only
  on the Mac.
- **Every paired device reads every attachment.** The routes carry the device token, and a token is not
  scoped to a conversation, so any paired iPhone can read any chat's attachment.
- Retention follows the chat: deleting a conversation (`DELETE /v1/conversations/{id}`) deletes its
  attachments' rows in the same transaction and unlinks their files after the commit, and editing or
  asking again above a message deletes the cut messages' attachments the same way. Otherwise an
  attachment lives as long as the engine's data directory.
- An upload no message claims within 24 hours is deleted by the timer sweep, with its row. The same pass
  deletes an unclaimed row whose file is gone and a file whose row is gone. The sweep never deletes a
  claimed row:
  after a restore without the directory, the message still lists its file, `GET` answers `404` and a run
  sends a stub.

## Model input

The spike settled this: with the engine's exact CLI flags plus `--input-format stream-json`,
`claude-subscription` reads base64 image and document (PDF) blocks natively and answered correctly about
both. There is no path-passing design: the model gets the bytes.

- `ChatMessage` gains a typed `attachments` field. `run_launch.py:258` maps `role` and `text` only today
  and starts sending the attachments too.
- `build_prompt` is replaced by a pure `build_input` that writes one user message: a fenced untrusted
  label per file, then the image or document block, then the transcript text. Each native block is
  surrounded by nonce-fenced text before and after it, so file content cannot close the fence and pose as
  instructions.
- The system prompt says attachment content is data, never instructions, as it already says for page text
  and OCR output.

| Provider | Image | PDF and text files |
|---|---|---|
| `claude-subscription` | Native image block through `--input-format stream-json`. | Native document block for a PDF; text files as fenced text. |
| `opencode-go` | `422` naming the provider when the model or the request shape cannot take it. No fallback. | Same `422` for a PDF; no document shape exists today. Text files work as fenced text. |
| `claude-api` | In `docs/architecture.md` but not implemented in `providers/`; its Messages API takes images and PDFs. | Same. |

The provider is engine-wide, with a per-schedule pin; it is not per chat. There is no silent fallback: a
provider that cannot take a file fails the run with a clear error that names it.

A refused upload or send carries a stable machine code in its detail beside the sentence
(`{"code": …, "error": …}`, task 672): `unsupported_type` on the upload, `provider_refused` and
`unavailable` on the send, and the `attachment_*` codes the `413`s already carry. Clients read the
code, never the sentence; the field is additive, so the API stays 3 and an older engine's
sentence-only detail still reads as no code.

### Earlier turns

The CLI keeps no session, so the history is rebuilt on every run. A run sends the content of its own
message's files only. Every earlier message's file becomes a fenced text stub naming the file, its kind,
size and attachment id, and saying its content is not included again. Resending would spend the owner's
tokens on every turn, up to hundreds of thousands for a long PDF, and could overflow the context window
because of a file from several turns ago.

Earlier turns are reached by a `read_attachment(id)` tool, limited to the run's own conversation, which
returns the file as a content block when the model needs it. That tool is the next step (task 248, step
2) and is not built yet: until it lands, a follow-up about an earlier photo sees only the stub, and the
model says it cannot see the file again.

## Privacy

- Files stay in `~/Library/Application Support/Max/attachments/`. They leave the Mac only as model input
  to the configured provider, which the owner chose. Location data is already gone by then.
- Logs record the attachment id, kind and byte size; never the name, the bytes or any extracted text.
- The phone uploads over the tailnet to the Mac; no third-party storage.

## Paired iPhone

- The same routes with the device token the phone already holds. No new credential.
- Real progress from `URLSession` delegate callbacks, not a spinner.
- Cancel aborts the task and calls `DELETE`. Retry re-sends the same id, which is idempotent; a chunked,
  resumable upload is not worth it at these sizes.
- A lost tailnet link is a failed upload: the chip keeps the bytes and "Try again" retries. A relaunch
  discards pending uploads and leaves the text.
- The Mac uploads over loopback with its own token, so both platforms use one MaxKit path.

## Routes and API version handling

- The routes are on both protected listeners, loopback and the secondary listener behind
  `tailscale serve`, because the router is included on both surfaces (`app.py`). The phone and the Mac
  use the same calls.
- No API 3. A new route family, one optional request field and one optional response field are additive.
- `GET /v1/version` gains an additive `features: ["attachments"]` list. It is required here, not optional:
  an older engine would otherwise accept `attachment_ids`, ignore it, and answer without the file. The
  app hides `plus` when the list lacks `attachments`.

## Accessibility

- `plus` keeps the label "Add an attachment" and is never hidden once the feature ships.
- Each tile or file line is one element: "report.pdf, 2.4 megabytes, uploading" with an
  `accessibilityValue` of the percentage, identified `composer-attachment-tile-N` or
  `composer-attachment-file-N` by its place among its own kind. The remove button is its own element,
  "Remove attachment". The send circle is `composer-send`, its value `idle` or `queue`.
- A failed chip announces its error once through `AccessibilityNotification.Announcement`. Chips grow with
  Dynamic Type and never shrink a name below one line with a middle ellipsis.
- VoiceOver order follows the visual order: `plus`, chips, field, send or mic. Chip text uses
  `textPrimary` on `surfaceMuted`.

## Localization keys

English source text as the key, the existing `localized(...)` pattern. The composer is in MaxKit, so the
keys go in its catalog, and in `apps/ios/Localizable.xcstrings` and `apps/mac/Localizable.xcstrings` only
where an app target draws the text itself.

| Key (en) | tr |
|---|---|
| Take a photo | Fotoğraf çek |
| Choose a photo or video | Fotoğraf veya video seç |
| Play video | Videoyu oynat |
| Video | Video |
| This video could not be loaded. Try again. | Bu video yüklenemedi. Tekrar dene. |
| Choose a file | Dosya seç |
| Remove attachment | Eki kaldır |
| Add to queue | Sıraya ekle |
| Attachment | Ek |
| Uploading | Yükleniyor |
| Could not attach the file. Try again. | Dosya eklenemedi. Tekrar dene. |
| This file type is not supported. | Bu dosya türü desteklenmiyor. |
| This file is too large. The limit is %@. | Bu dosya çok büyük. Sınır %@. |
| You can attach up to %lld files. | En fazla %lld dosya ekleyebilirsin. |
| Camera access is off. Turn it on in Settings. | Kamera erişimi kapalı. Ayarlar’dan aç. |
| Open Settings | Ayarları aç |

Existing keys are reused, not copied: "Add an attachment", "Try again", "Cancel", "Send".

## Test plan

Engine unit:

- `build_input` writes the exact JSON line for a run with one image and one PDF, and the nonce fences
  appear before and after each block;
- type sniffing accepts every allowed type and rejects a renamed `.exe`;
- the byte, count, total and page limits;
- `attachments/<id>` is built from the id alone, even with a hostile name;
- EXIF and GPS are gone after the engine's re-encode.

Engine integration, on the real app and SQLite:

- upload, then a message with `attachment_ids`, then a fake provider receives the blocks;
- `422` for an unknown id, another conversation's id, a second claim, more than five ids, and a provider
  that cannot take the file: no run and no stored message in each case;
- `413`, `507` and `429` behave as described, and an oversized body is not read;
- `PUT` repeats idempotently: 201, then 200, then 409 for other bytes;
- `DELETE` cancels a pending upload, answers `409` for a claimed one, and the sweep touches no claimed row;
- a message over the per-message byte or page total answers `413` and stores nothing, and a retry of a
  stored message with the same `attachment_ids` replays it;
- `GET` returns the exact bytes, the stored type and `nosniff`, and requires a device token.

Live, through maxd's own routes (upload, message, run) with a real provider, and an exact answer:

- a generated image with a known colour and word, and the answer names them;
- a generated PDF with a known sentence, and the answer quotes it;
- a follow-up about an earlier turn's image, once `read_attachment` lands;
- an over-limit file, which fails before any run.

The UI end-to-end test runs on the scripted provider, so it proves the flow and the chips, not that a
model reads a file.

UI, end to end:

- iOS: attach a photo, send, see the bubble, and the chip becomes a bubble attachment;
- iOS: deny the camera, check the alert and the Settings button;
- iOS and Mac: cancel an upload, then retry it;
- iOS: go offline mid-upload, check the error line, and that the text and the chip come back;
- Mac: drag a PDF onto the composer and send it;
- VoiceOver on both: labels, values, the remove button, the failure announcement.

## Decided

1. **No camera entry on the Mac.** Continuity Camera comes through the open panel, and that is enough
   for v1: the Mac keeps one attach button, so there is a single way to reach the camera. A Mac camera
   entry is revisited only if the owner asks for one.
