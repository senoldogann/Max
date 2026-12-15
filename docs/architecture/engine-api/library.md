# Max architecture: engine and API: library listing

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **Library listing:** `GET /v1/library` lists every file Max keeps a stored record of, newest
  first, with the same required `limit` (1–200) the other list routes take. Each item carries its
  id, `kind` (`file`, or `media` for images — and videos once a source records them), `source`
  (`you` for the owner's attachment uploads, `max` for what Max wrote, `web` for browser
  downloads), the file `name`, its `content_type`, `size` in bytes, `created_at` and the
  `conversation_id` it belongs to (nullable). Today only attachment rows carry a complete record,
  so the list holds the owner's uploads (`you`) and the pictures Max drew (`max`); browser
  downloads and files Max wrote with its file tools keep no record with these fields yet, so their
  sources are left for a follow-up. The route is guarded: `GET /v1/version` lists `library` in
  `features`, and the apps ask only when the name is listed.
