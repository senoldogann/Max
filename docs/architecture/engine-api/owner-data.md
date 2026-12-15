# Max architecture: engine and API: owner data

Part of [Max architecture: engine and API](../engine-api.md).

## Operations

- **Owner data (`data_export`):** Settings → Privacy (both apps, listed once the engine's
  `GET /v1/version` lists this feature) reads `GET /v1/privacy`, downloads one
  `application/zip` from `GET /v1/privacy/export`, and erases from `POST /v1/privacy/erase`. The word
  `erase`, typed by the owner, is required everywhere; a paired device must also send a device proof
  with target and purpose `erase`, while the Mac's local device needs only the word, because a Mac
  without Touch ID must still be able to erase. The erase stops every run, revokes and unpairs every
  paired device, deletes the owner's rows and files, reseeds SOUL.md and MEMORY.md from the shipped
  templates, and keeps `settings.json` and this Mac's own credential so Max keeps running. The archive's
  entries and the erase's exact removals are in [Privacy](../../privacy.md).
