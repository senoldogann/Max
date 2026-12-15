# Max architecture: engine and API: secret cards

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **Secret cards:** the `request_secret` tool asks the owner for a password, API key or code on a
  private card in chat (task 576); the run waits like it waits for an approval, with the same timeout
  and stop behavior, and the `secret_requested` / `secret_resolved` run events carry the card's copy
  and outcome only. `GET /v1/secret-requests?status=pending` lists open cards,
  `POST /v1/secret-requests/{id}/save` takes `{"value": ..., "proof": ...}` and
  `POST /v1/secret-requests/{id}/cancel` cancels. A save is proved like an approval allow (target
  `secret_request:{id}`, purpose `secret_save`); a cancel needs no proof. The value crosses only into
  the vault seam (`maxd/secret_requests/vault_seam.py`): it is never stored, evented, logged, pushed
  or returned, and the model learns only the saved entry ref or the cancellation. Until tasks 309/310
  wire the signed vault helper behind the seam, a save answers 503 `vault_unavailable` and the card
  stays pending.
