# Max architecture: agent and approvals: notifications

Part of [Max architecture: agent and approvals](../agent.md).

- **Notifications:** maxd sends APNs pushes directly with the owner's `.p8` key (no server): run finished, approval
  needed (actionable), run blocked, run failed, schedule disabled, SOUL.md changed. An approval push carries the
  `APPROVAL` category (Allow and Deny) only when every category the approval covers is one every supported app
  knows (`CATEGORIES_KNOWN_TO_SUPPORTED_APPS` in `approvals/types.py`); an approval covering a newer category
  carries `APPROVAL_DENY_ONLY` (Deny only), and an app too old to have registered that category shows no action,
  so the lock screen never offers Allow for an approval the app cannot describe. A category moves into the known
  set when the API version that introduced it becomes the oldest supported; Run Commands is still outside it. An
  approval whose card has a Command row, or whose title key does not name the whole action (a memory, goal or
  schedule write, the generic card), carries `APPROVAL_OPEN` (Open and Deny, no Allow) whatever its categories. Each device stores the
  APNs environment of its build with its push token. Approval and blocked-run pushes are Time Sensitive when
  iOS permits it; every other push stays Active. Pushes with a known chat group by its opaque ID, never by
  preview text or run ID. Signed iPhone builds require the Time Sensitive Notifications capability and matching
  provisioning; verify Focus delivery on a signed device.
  The APNs host (sandbox or production) follows the phone, not a Mac-wide setting. A chat run pushes its finished reply
  (the first words as the body, the `conversation_id` beside it) or why it failed, and only when no device held the
  run's event stream: a device reading the stream already has the reply on screen. A chat the owner stopped and a
  used-up usage window stay silent there, since the stop is the owner's own act and the window has its own push.
  A blocked run pushes once per usage
  window, and only for runs the owner can open; when the provider said when the window resets, the blocked
  push also carries `resets_at` (epoch seconds) beside the unchanged body. A schedule counts its failures in a
  row (a success or switching it on resets the count; a blocked, desktop-readiness or account/network
  (`auth`/`entitlement`/`transient`) run never feeds it): the
  first failure after a success pushes once, the rest of the streak stays silent, and the tenth switches the
  schedule off and pushes the final message. The count is kept whether or not pushes are configured. A finished push carries the prompt
  excerpt as its title; when the run has no prompt left the phone looks the "Scheduled work" title up in its
  own catalog, and when the run left no reply it looks "Finished." up the same way, so no English text the engine built reaches a Turkish screen.
  Tapping a finished push opens its chat (`conversation_id`); its `RUN_FINISHED` category also offers a reply
  text input that needs an unlocked device and sends the answer to that chat (task 461, `docs/architecture/apps/notification-reply.md`).
  Allow or Deny on an approval push is sent before
  the phone tells iOS it is done; one that does not reach maxd posts a local "couldn't allow/deny, open Max" notice.
  The phone registers its token again on every connection that reaches maxd.
  While any client reports itself in the foreground on the live socket (`{"presence": "foreground"}`,
  repeated while it stays there and expiring after 90 seconds without a newer report), maxd sends no
  alert that does not need the owner's answer — run finished/failed/blocked, identity/soul and the
  daily ideas alert wait or stay silent — to any device; approval, secret and owner-help pushes
  always go, and silent background wake-ups still go so the foreground client refreshes. A client
  that never reports presence (an old app) keeps the behaviour above (task 884).

- **Daily Ideas:** Settings → Notifications has one live switch shared across Mac and iPhone, on by default.
  It only affects automatic suggestions, not manual refresh, approvals, or scheduled work. When APNs is
  configured the alert shows only a fixed Ideas title; tap it on iPhone to open Ideas. Max sends in the
  Mac's local time from 09:00 to 22:00 (not including 22:00), at most once per calendar day. It holds
  new suggestions overnight and skips batches no longer available. After 14 calendar days without an
  accept or dismiss, alerts pause; respond to an idea or switch alerts off and on to resume. A missing
  provider acknowledgment is never retried.
