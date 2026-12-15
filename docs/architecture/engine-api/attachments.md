# Max architecture: engine and API: composer attachments

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **Composer attachments:** a device uploads a photo, a PDF or a text file before it sends the message that
  carries it (`docs/composer-attachments.md`). `PUT /v1/attachments/{id}` takes raw bytes with the client's
  UUID v4 `id`, the chat in `X-Max-Conversation-Id` and the original name, percent-encoded UTF-8, in
  `X-Max-Filename`; 201 on create, 200 on a repeat of the same body, 409 for other bytes under the same id.
  `GET /v1/attachments/{id}` returns the stored bytes with their media type and `X-Content-Type-Options:
  nosniff`; `DELETE` removes an upload no message claims and answers 409 once one does. The body is streamed
  to a temporary file in `attachments/` (0700, files 0600, excluded from Time Machine) and hashed as it
  arrives, so `Content-Length` is never trusted; a body over 20 MiB answers 413 without being read to the
  end. The engine is the authority on the type, decided by the bytes: JPEG and PNG (metadata and location
  data stripped again here, longest edge 2048 px, 5 MiB), PDF (20 MiB, at most 100 pages), and a UTF-8 text
  file whose suffix is one of `.txt`, `.md`, `.markdown`, `.csv`, `.json` (5 MiB). Anything else answers 422.
  A per-device rate answers 429, a 2 GiB store quota answers 507, and a sweep on an hourly timer deletes an
  upload no message claimed within 24 hours, a row whose file is gone, and a file whose row is gone.
  `POST /v1/conversations/{id}/messages` gains optional `attachment_ids` (at most five, each an unclaimed
  upload of that chat); the message and the claim commit in one transaction, and an unknown, other-chat or
  already-claimed id, or a provider that cannot read the file, answers 422 with nothing stored and no run.
  `text` may then be empty, and unknown body fields are refused. Message responses gain `attachments`
  (`id`, `kind`, `name`, `byte_size`, `width`, `height`), empty when there are none. The run's prompt carries
  the files: the Claude CLI gets base64 image and document blocks through `--input-format stream-json`, and a
  text file goes in as nonce-fenced untrusted text for every provider. Only the answered message's files are
  sent; an earlier message's files become a fence naming each file and its id. A message's files together
  stay within 20 MiB and 100 PDF pages, else `413`. `GET /v1/version` lists `attachments` in `features`,
  with the limits in `attachment_limits`, and the apps hide the attach button when the feature is missing:
  an older engine would otherwise answer without the file.
