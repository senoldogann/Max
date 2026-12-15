# Max architecture: engine and API: signed hooks

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- **Signed hooks:** an outside caller (CI failing, an iPhone Shortcut, a monitor) starts a schedule
  now with `POST /hooks/{schedule_id}` on either listener, without a device token or the `X-Max-API`
  header; the HMAC is the only auth. The caller sends `X-Max-Hook-Timestamp` (unix seconds) and
  `X-Max-Hook-Signature: sha256=<hex HMAC-SHA256(secret, "<timestamp>." + raw body)>`, compared in
  constant time. The timestamp must sit within 300 seconds of the Mac's clock, judged on the same
  clock reading as the replay check, and an accepted signature is remembered in memory for twice
  that window after its timestamp, so the same signed
  request sent twice starts one run and the repeat answers 401; a restart forgets the set, and a
  caller that sends the same payload twice signs each call with its own timestamp. The body is raw
  UTF-8 text up to 64 KiB (413 over, 422 not UTF-8), empty allowed. Every authentication failure —
  unknown schedule, no secret, bad or stale signature, replay — answers the same
  `401 {"detail": {"code": "hook_unauthorized", …}}` and logs one `hook_rejected` line with the
  schedule id and a reason code, never the payload, secret or signature. Accepted hooks are
  rate-limited per schedule to 10 per rolling minute (429 with `Retry-After`); rejected attempts
  have their own budget of 60 per rolling minute, keyed by the path id and spent before the
  secret is read (a call that then proves itself gets its place back, and a failed Keychain read,
  503, keeps it), so concurrent bad calls read the secret at most 60 times and an unknown id turns
  to 429 exactly like a real one. Each limiter holds at most 10,000 ids, refusing a new unknown id
  with 429 at the cap, and drops expired ids at least once a minute while it is used. The schedule
  is looked up before a place is spent only when the full limiter refuses a new id, to tell a real
  id from an invented one, so any other 429 reads no database: at the cap a real schedule's id is still admitted and may add one key of its own, so a
  flood of invented ids cannot lock a real schedule out; the flood itself adds no unknown key past
  the cap. An unknown id is checked against a dummy secret for the same HMAC cost; what is left is
  the Keychain read a real id costs and, at a full cap, its admission where an invented id is
  refused, and schedule ids are 128-bit random hex, so the route does not offer enumeration. A
  disabled or provider-blocked schedule answers 409 and never starts. An admitted call answers
  `202 {run_id, conversation_id, schedule_id, state}` with state `started`, or `queued` with null
  ids while it waits behind due slots under the same scheduled concurrency cap (the scheduler
  hold holds it in line the same way); a queued call's
  payload lives in memory only, so a restart loses it; stop everything drops waiting hook calls,
  and a call that waited is re-checked at launch and dropped when its schedule was switched off,
  deleted or changed. The run is an ordinary scheduled run — fresh chat, the schedule's provider
  and desktop need, the signed-hook firing frame — but always at Ask Risky, whatever the schedule's
  mode (`HOOK_APPROVAL_MODE` in `schedules/hooks.py`): the payload is untrusted and the taint effects
  are not built, so until conversation taint lands a Full Auto schedule's hook run still asks before
  anything risky. It claims no slot, so `last_slot` and the schedule's own timing are untouched. The payload goes
  into the stored turn after the schedule's prompt, in a fenced block labelled as untrusted data
  from the hook caller; the fence grows past any backtick run in the payload. The conversation is
  tainted from its first step: `mark_hook_conversation_tainted` in `store/run_queue.py` is the seam
  that sets the flag in the transaction that creates the chat, and until conversation taint lands
  it is empty and the fence is the mitigation. The per-schedule secret (256 bits) lives only in the
  `Max` Keychain service, account `hook:{schedule_id}`, written through `/usr/bin/security -i` with
  the command on stdin so it never appears on argv, and never in the database, a log or the activity
  record. A device-authenticated `POST /v1/schedules/{id}/hook-secret` rotates it (a Full Auto
  schedule's rotation also needs a device proof, purpose `hook_secret`, as in
  `docs/device-proof.md` section 4; otherwise 403 `needs_device_proof`; a proof sent with an Ask
  Risky rotation is verified and consumed too) and returns
  `{schedule_id, hook_path, secret}` once with `Cache-Control: no-store`; `DELETE` on the same path
  removes it, deleting the schedule removes it too, switching the schedule to Full Auto removes it
  (the owner re-arms it with a proof), and `ScheduleOut.hook_enabled` says whether one
  exists without ever returning it.
