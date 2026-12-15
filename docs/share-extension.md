# Share extension: links, text and files into Max

Task 444. Max appears in the iPhone and Mac share sheets. The owner
shares a link, text or up to five files, adds a note, picks a new chat
or the current chat, and taps Send. The extension keeps the share in
the App Group inbox (`ShareInbox` in MaxKitShare, the only product the
extensions link, so the rest of MaxKit stays out of them); Max
sends it when it next opens, files through the attachment upload
(`docs/composer-attachments.md`). The extension never holds the device
token, so a share made while the Mac is unreachable waits in the inbox
instead of being lost. Nothing is kept before Send is tapped.

## Owner step: the App Group capability

The inbox lives in the App Group `group.dev.senoldogan.max`, declared
in the entitlements of both apps and both extensions. Before a signed
build can use it, the owner enables App Groups for the app ids
`dev.senoldogan.max` and `dev.senoldogan.max.share` in the developer
portal and adds the group to both. Until then an unsigned build still
builds, and the sheet says the share could not be kept.

## Slices

1. The App Group inbox and the shared sheet, with tests; split into
   the MaxKitShare product the extensions link on their own.
2. Both extension targets, the App Group entitlements, this note.
3. The drain's foundation: the MaxKit attachment upload, delete and
   attachment-carrying send, and the persisted drain state
   (`drain.json` beside the payload: conversation id, attachment ids,
   `message_id` = the payload id, and a refusal when maxd refuses the
   share for good), written before the first upload so a retry replays
   instead of duplicating.
4. The drain itself in both apps: triggers on open and connection,
   one flight at a time, HEIC converted to JPEG at a 2048 px long
   side, a refused share (413/422) skipped into a visible "Could not
   share" row with Remove and, for a provider refusal only, Retry;
   the sheet enforces the 20 MiB per-message total and refuses movies
   and unsupported types up front.
5. Simulator check sharing a Safari link; Mac share sheet check.
