# Max architecture: engine and API: secret cards

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **Secret cards:** the `request_secret` tool asks the owner for a password, API key or code on a
  private card in chat (task 576); the run waits like it waits for an approval, with the same timeout
  and stop behavior, and the `secret_requested` / `secret_resolved` run events carry the card's copy
  and outcome only. `GET /v1/secret-requests?status=pending` lists open cards,
  `POST /v1/secret-requests/{id}/save` takes `{"value": ..., "proof": ...}` and
  `POST /v1/secret-requests/{id}/cancel` cancels. A save is proved like an approval allow (target
  `secret_request:{id}`, purpose `secret_save`); a cancel needs no proof. The apps send the
  proof in the first save request when the device holds a proof key; only a keyless device
  starts with bearer. The value crosses only into
  the vault seam (`maxd/secret_requests/vault_seam.py`): it is never stored, evented, logged, pushed
  or returned, and the model learns only the saved entry ref or the cancellation. Until tasks 309/310
  wire the signed vault helper behind the seam, a save answers 503 `vault_unavailable` and the card
  stays pending.
- **A Save admitted before Stop (task 850):** if its vault write succeeds after the run begins ending,
  the owner gets a saved receipt once that card expires and the ledger records the entry. The late
  response contains no entry ref and the stopped run keeps its expired event, never the saved ref.
  A deleted card is not recreated, and a receipt write failure is not counted as a success.
  New saves after the run begins ending are refused. A delayed expiry event cannot replace an owner's
  saved receipt in the open chat.
