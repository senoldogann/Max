# Max architecture: engine and API: pairing and devices

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **Pairing and devices:** the Mac's local token can create a five-minute, single-use code at
  `POST /v1/pairing`, list offers at `GET /v1/pairing/pending` (each with `expires_at`, when silence revokes it), and approve or deny at
  `POST /v1/pairing/pending/{id}/decision`. The local `GET /v1/pairing/events` stream sends
  `pairing_pending` snapshots for the prompt. Each pending offer and each listed device carries
  `proof_key`, true when the device enrolled a proof key, so the owner sees before approving whether
  that device will later be able to loosen permissions; the key itself is never sent. `POST /v1/pairing/exchange` is available on both
  listeners. It rate-limits attempts before parsing, caps requests at 4 KiB, and returns a pending credential. It cannot call the API
  until approved; denial or two minutes without approval revokes it. A device is active, waiting,
  expired or revoked; `engine/src/maxd/store/device_status.py` is the one place that decides which.
  `GET /v1/devices` lists active
  devices. `DELETE /v1/devices/{id}` removes a paired device from the Mac, or from the device itself,
  and closes its open run and live streams. The Mac credential cannot be removed through this route.
