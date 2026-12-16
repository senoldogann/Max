# Max architecture: engine and API: crash recovery

Part of [Max architecture: engine and API](../engine-api.md).

## Operations

- **Crash recovery:** launchd keeps MaxAgent alive; on start maxd marks runs that were in flight as
  interrupted (one `interrupted` error event each, which the apps show in the chat and Activity; no push is
  sent), leaves owner messages that were still waiting in the queue, and deletes any `.system-prompt-*.txt` a
  crashed run left in the data dir. A run cut off that way — or by a provider error or the watchdog, never
  by the owner's stop — can be resumed: `can_resume` on the chat failure and the activity row says so, and
  `POST /v1/runs/{run_id}/resume` starts a new run in the same conversation, briefed by a system note
  listing the steps that completed, the step cut off, and every outward call (send, delete, payment,
  desktop act and their kin; unknown tools count as outward) as one that may already have happened and
  must be checked before repeating. Read-only calls may repeat. One `run_resumes` row per original run is
  the once-only record for both that manual resume and the automatic scheduled retry (see Schedules); a
  resumed run stores no owner message, and its reply takes the cut-off failure's place in the chat. It
  answers the original owner message: that message's files travel as content, and if the resume is cut
  off too, its own failure (with its own `can_resume`) replaces the earlier one on that message.
  In chat history the owner message keeps its id, text and files, but `run_id` and `run_state` follow
  the latest attempt, including while it runs and after it succeeds. Only that attempt can offer Resume.
  Replaying the original send still identifies the original run. Scheduled event rows keep their slot's
  run id for feed and notification links. Under
  OpenCode Go, which sends only the message a run answers, nothing is resumable: `can_resume` is false
  and the route answers 409 without spending the once-only claim. `web_fetch` and `browser_check`
  count as outward (a GET can commit; the check presses a button).
  maxd holds an exclusive lock on `<data dir>/maxd.lock` from start until
  the process ends, so a second maxd on the same data directory writes one `data_dir_in_use` log line and
  exits with status 1 before it opens the store.
  Schedules are idempotent per slot.

- **A run without a model (task 691):** an instant run is marked in the store when claimed, and
  a cut-off instant run is never resumable (`can_resume=false`): its one desktop step is never
  replayed by a resume. Revise re-runs only on an explicit owner edit. SOUL.md and MEMORY.md
  standing rules reach only the model, so no standing rule can resurrect or redirect the step.
