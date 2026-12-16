# Max architecture: apps: notification reply

Part of [Max architecture: apps](../apps.md).

## Apps

- **Answering a finished run from its notification (task 461):** the finished-run notification carries a text input
  (`RUN_REPLY`) on the iPhone and on the Mac's local banner, built once in MaxKit (`notificationReplyAction()`) with
  `.authenticationRequired`: a reply is a full owner message, so it needs an unlocked device, as Allow and Deny do,
  and the owner still answers from the lock screen after Face ID or Touch ID. The answer goes to the chat the
  notification names, never another, through the same idempotent `PUT /v1/conversations/{id}/messages/{message_id}`
  the offline composer uses, with a message id made once when the owner types. Both apps send through MaxKit's
  `NotificationReplySender`. It stores the entry *before* the send, one 0600 JSON file per answer under
  `Application Support/Max/NotificationReplies/<pairing scope>/` (0700, excluded from backups, protected until first
  unlock on iOS, deleted on unpair), so a process killed mid-send keeps the words. A delivery removes it; a refusal
  (the chat was deleted, a 4xx) removes it with a local "not sent" notice quoting the words, and the same notice goes
  out when an entry expires (`NotificationReplyQueue.lifetime`, one day) or the cap of 20 pushes the oldest out. A
  failure that does not say maxd refused it — no client yet, a lost connection, a 5xx while maxd restarts, a 426 —
  keeps the entry with a "waiting to send" notice; the retry is the same message id, so it can never become two
  messages, and delivery takes the notice down. Tapping either notice opens the chat. While an answer waits, its
  chat shows it as a queued owner message ("Waiting to send" offline), so the owner does not type it again. The
  iPhone sends queued answers on every usable connection and whenever Max comes to the front; the Mac after every
  poll that reached maxd, after the approval banners.

- **Mac notifications (task 788):** a finished-run banner or an approval banner names the verified local
  device and engine environment that produced it. A reconnect uses the current authenticated client only for
  entries bound to that same origin. Unbound or different-origin decisions never go out automatically; review
  them in Approvals. A held reply stays in the queue until its existing expiry or cap and its review notice
  offers copying the full text, never sending it through the current connection.
