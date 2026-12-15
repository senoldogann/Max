# Max architecture: apps: writing while unreachable

Part of [Max architecture: apps](../apps.md).

## Apps

- **Writing while Max is unreachable:** in a chat that exists, a lost connection leaves the composer on. A message
  sent then is written to the pending-message journal (`PendingChatStore`, phase `waiting`, nothing posted) and
  shows "Waiting to send" under its bubble; the cache never holds it. A new chat, a rejected token and an API
  version mismatch keep the composer off: creating a conversation needs the engine, and the others would refuse
  the post anyway. Order: the journal is read back by (date, id) and a new entry's date is never at or before the
  newest queued one (`orderedJournalDate`), so messages post oldest first, one at a time. Duplicates: when the
  connection watch sees the engine, the queue posts each entry with `PUT /v1/conversations/{id}/messages/{message_id}`
  using the journal id as the message id, which the engine accepts idempotently; the entry is deleted only on the
  engine's acknowledgement. An entry whose post is cut off by a dropped connection stays `postedWithID` on an engine
  with the chat queue and repeats the same PUT on the next connection, so it never needs review and never becomes
  two messages. Without the queue (an old engine) the ambiguous entry still goes to review, as before.
