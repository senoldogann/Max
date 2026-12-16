# Max architecture: engine and API: API

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **API:** FastAPI. Except for health and pairing exchange, requests carry a device token. Loopback is not
  exempt, because `tailscale serve` delivers phone traffic on loopback too. The Mac app reads its own token from a 0600 file maxd writes. Run events have a
  monotonic id in SQLite and SSE resumes from `Last-Event-ID`, because iOS kills streams in the background. The
  OpenAPI schema is committed as `engine/openapi.json`, the accepted API contract: a test fails when the
  schema the engine generates (`engine/scripts/generate_openapi.py`) drifts from it, and a breaking removal
  (path, field or enum value) against the previous committed schema passes only when
  `engine/accepted-breaking-changes.md` lists it with a reason; regenerating alone does not accept it.
  No generation step feeds the apps: the MaxKit models are hand-written and mirror the wire shapes by hand.
  A `text_delta` with `starts_turn: true` starts a new reply candidate and replaces any prior provisional
  candidate for that run. Its two leading line feeds separate the journal's turns, not the new candidate's
  text. The field is absent from ordinary deltas and from older engines; both mean append.
  The apps stop runs through
  `GET /v1/runs/active`, `POST /v1/runs/{run_id}/stop` and the `POST /v1/runs/stop` kill switch; a stopped run
  ends with one `interrupted` error event, and the kill switch ends runs without pausing schedules. A
  run that has not finished within its time limit, counted from its start (approval waits included), is
  stopped the same way, ending with one `timed_out` error event: 30 minutes for chat and scheduled runs, 5 minutes for a
  memory tidy and for a tool-free text job (ideas). At most two scheduled runs are in flight at once; when
  the Mac wakes and many slots are due together, the rest wait in slot order, unclaimed, and start as
  running ones end. Chat runs are never held back by that limit. A run without tool access (OpenCode Go)
  gets a base prompt that names no tool and says it cannot browse or save in this mode.
