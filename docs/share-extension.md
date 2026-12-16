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
4. The drain engine in MaxKit (`ShareDrain`): oldest first, one
   flight, state before upload, coded refusals skipped.
5. Sheet limits and image conversion: the sheet refuses what maxd
   cannot take (an unknown type, a sixth file, over 20 MiB in
   total) and converts HEIC and oversized pictures to JPEG at
   2048 px before keeping them; the drain converts again as a guard
   for shares kept earlier. An MP4 or MOV video is kept by file copy
   and uploaded from its kept file, never read into the extension's
   memory; it counts toward the five-file and 20 MiB totals
   and has its own 200 MiB per-file cap (the engine's video cap).
6. Wiring triggers: one `ShareDrainCoordinator` per app binds the
   drain to each usable client and drains on launch, on return to
   the foreground and when a chat opens.
7. The refused row: one "Could not share" card at the top of each
   app's root (the active window only on the Mac), listing up to
   three refused shares and counting the rest, each with its
   localized reason, Try again only where the refusal is
   retryable, and a Dismiss that drops the share.
8. Simulator check sharing a Safari link; Mac share sheet check.
9. Task 673: unpairing and the owner erase clear the inbox in
   both apps (the extension's shared container included), so
   one pairing's shares never reach the next; a blocked share
   (corrupt or mismatched drain state) joins the "Could not
   share" card with Dismiss only.
