# Max architecture: engine and API: composer attachments

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **Composer attachments:** a device uploads a photo, a PDF, a text file or a video before it sends the message that
  carries it (`docs/composer-attachments.md`). `PUT /v1/attachments/{id}` takes raw bytes with the client's
  UUID v4 `id`, the chat in `X-Max-Conversation-Id` and the original name, percent-encoded UTF-8, in
  `X-Max-Filename`; 201 on create, 200 on a repeat of the same body, 409 for other bytes under the same id.
  `GET /v1/attachments/{id}` returns the stored bytes with their media type and `X-Content-Type-Options:
  nosniff`; `DELETE` removes an upload no message claims and answers 409 once one does. The body is streamed
  to a temporary file in `attachments/` (0700, files 0600, excluded from Time Machine) and hashed as it
  arrives, so `Content-Length` is never trusted; a body over 200 MiB answers 413 without being read to the
  end. The engine is the authority on the type, decided by the bytes: JPEG and PNG (metadata and location
  data stripped again here, longest edge 2048 px, 5 MiB), PDF (20 MiB, at most 100 pages), a UTF-8 text
  file whose suffix is one of `.txt`, `.md`, `.markdown`, `.csv`, `.json` (5 MiB), and a video (200 MiB,
  no duration limit) whose first box is `ftyp` with an MP4-family major brand (`video/mp4`) or the
  QuickTime brand (`video/quicktime`); a malformed `ftyp` or an unknown brand is refused. Anything else
  answers 422.
  A per-device rate answers 429, a 2 GiB store quota answers 507, and a sweep on an hourly timer deletes an
  upload no message claimed within 24 hours, a row whose file is gone, and a file whose row is gone.
  `POST /v1/conversations/{id}/messages` gains optional `attachment_ids` (at most five, each an unclaimed
  upload of that chat); the message and the claim commit in one transaction, and an unknown, other-chat or
  already-claimed id, or a provider that cannot read the file, answers 422 with nothing stored and no run.
  `text` may then be empty, and unknown body fields are refused. Message responses gain `attachments`
  (`id`, `kind`, `name`, `byte_size`, `width`, `height`), empty when there are none. The run's prompt carries
  the files: the Claude CLI gets base64 image and document blocks through `--input-format stream-json`, and a
  text file goes in as nonce-fenced untrusted text for every provider. A video's bytes go to no provider:
  its fence carries a stub saying Max cannot watch videos, so a video message runs on every provider.
  Only the answered message's files are sent; an earlier message's files become a fence naming each file
  and its id. A message's non-video files together stay within 20 MiB and 100 PDF pages, and its videos
  within 200 MiB together, else `413`. `attachment_limits` publishes `video_max_bytes` and
  `video_media_types` beside the other limits; `max_message_bytes` stays the non-video total. `GET /v1/version` lists `attachments` in `features`,
  with the limits in `attachment_limits`, and the apps hide the attach button when the feature is missing:
  an older engine would otherwise answer without the file.
- **Card pictures:** a result card may carry a picture the engine fetched and stored itself (task 626,
  `docs/rich-replies.md`). The card names only a random media id; the third-party address stays in the
  engine (kept as its hash), so the app never loads from, or leaks a request to, the shop's host.
  Under Allow, only when a card names no `image_url` is its own link fetched once to find its
  picture, and that is the trade-off; with an `image_url`, only that address is fetched.
  `GET /v1/media/{media_id}` is a protected device route like the rest: it needs the device token and
  `X-Max-API: 3`, and answers the stored bytes with the row's own media type (one of `image/png`,
  `image/jpeg`, `image/gif`, `image/webp`, `image/avif`, decided by the bytes at fetch time, never the
  host's header alone), `X-Content-Type-Options: nosniff` and `Cache-Control: private, max-age=86400`.
  An unknown id, a row whose file is gone and a file whose size is not the row's all answer the same
  `404`, so the route says nothing about which pictures exist. `GET /v1/version` lists `card_media` in
  `features`, and the apps ask for a picture only when the name is listed; without it a card draws its
  letter tile. Stored pictures are a cache, not an archive: the store keeps at most 200 MiB and a save
  past the cap evicts the oldest pictures first, so a card whose picture was evicted answers `404` and
  draws its letter tile; deleting a conversation deletes the pictures only its cards referenced.
