# Max architecture: engine and API: chat message queue

Part of [Max architecture: engine and API](../engine-api.md).

## Operations

- **Chat message queue (API 2):** a device may post while a reply is active. The engine commits the owner
  message and its run together, then claims the oldest waiting item only when that chat is idle. Different
  chats can still run independently. The prompt sees only its owner message and earlier turns, not later
  waiting messages or work stopped before its turn. A running reply's approval still blocks that chat.
  Devices discover support from the optional `chat_queue` capability on `GET /v1/version`.
  The native clients save a private, per-pairing pending message under Application Support before clearing
  the composer. Retrying `PUT /v1/conversations/{id}/messages/{message_id}` with the same UUID and text is
  safe. A rollback to a daemon without the PUT route cannot accept a duplicate. The POST route remains for
  older clients. A different chat or text for an existing UUID fails with 409. An ambiguous legacy POST is
  kept for owner review, not resent automatically. Acknowledgements and linked owner history use the same
  `run_state` values: `queued`, `running`, `done`, `error`. Legacy rows may omit the field. Replies and error
  events are bound to that run, not to message timestamps. `GET /v1/runs/active` lists unfinished work with
  `status` (`queued` or `running`). Both intentionally count for the forced settings-restart check, because a
  settings change can also invalidate the provider selected for waiting work.
  The optional SSE query `include_started=true` signals actual start without assigning a
  resume ID to the state cue. An older client receives only the previous event types. Max fixes the approval
  mode at claim, never silently switches providers, and records the reply, terminal event and status atomically.
  Stop everything ends waiting work along with current runs, without starting it as a side effect of stopping.
  If reading its snapshot of in-flight runs fails, nothing is stopped, no chat is resumed and no scheduled
  slot drains, so no queued message starts as a side effect of the failure; the pause lifts, the error
  answers the request, and the waiting messages stay waiting until the next advance or the owner presses
  Stop everything again. If one run cannot be stopped, every other run is still stopped, including that chat's waiting messages,
  which end with the same `interrupted` event as in a successful stop everything; the failed run stays
  active and visible, and the request answers 500 naming it. A message the owner sends that chat afterwards
  is new work: it queues behind the run that could not be stopped and starts when that run ends. Only a
  double failure, where ending a waiting message fails too, leaves that message waiting, held in memory:
  none of the held waiting messages starts by itself, and none ever starts afterwards. The next advance of
  the chat, whether from the owner's next message, a hand stop, or the end retry below after an owner
  message has un-held the chat, ends each held waiting message with the same `interrupted` event instead
  of claiming it; the owner's new message itself still queues and runs, and a second stop everything ends
  held waiting messages too. If that end write fails again, the message stays waiting, no claim passes it,
  and the advance retry tries again. The held mark is in memory only, with no store column: it does not
  survive a restart, so a leftover held waiting message is ordinary queued work to the resume after a
  restart and may start then. A stop-everything request is cancelled only when maxd shuts down while it
  runs (requests still running two seconds into a shutdown are cancelled; a client that disconnects or
  times out cancels nothing, and the clients do not retry it). Its remaining stops then finish before the
  shutdown does, as if it had not been cancelled: no waiting message they end starts, then or after the
  restart. Only the answer is lost, and a stop that fails is logged; a waiting message whose end also
  failed is held as above, and its mark is lost on that restart. A queue advance that fails on a transient
  store error (locked, busy, I/O) is tried again after 1, 5 and 15 seconds, then logged as
  `chat_advance_failed`; the same schedule retries ending a claimed run whose start failed and listing the
  waiting chats when the queue resumes, and that resume drains the scheduled queue whatever its chat part
  did, with a chat held back by a failed stop everything staying held across resume retries, so its held
  waiting messages stay waiting through them. If stop everything held a chat whose failed start's end
  write is still retrying, that retry still ends the row but starts none of the chat's waiting messages by
  itself: a held waiting message then waits for the owner's next message, a hand stop, a second stop
  everything or a restart, and the first three end it instead of starting it. A message the owner sends
  inside that retry window, after stop everything has finished, un-holds the chat and ends any held
  waiting message at once; the retry that ends the row then advances the chat so the owner's new message
  runs. A claimed run that still cannot be ended is logged as `chat_failed_start_end_failed` with its run
  id; new work in its chat then moves only when the owner stops that run by hand or maxd restarts, because
  a next message queues behind the still-running row.
