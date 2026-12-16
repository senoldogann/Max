# Max architecture: engine and API: approvals

Part of [Max architecture: engine and API](../engine-api.md).

## Engine (maxd)

- `GET /v1/approvals?status=pending` lists
  open approvals and `POST /v1/approvals/{approval_id}/decision` with `{"allow": bool}` answers one.
  `status` repeats, so one request lists several statuses newest first across them all.
  Each approval carries its run's `conversation_id` and `conversation_title` (the schedule's prompt for
  a scheduled run) and its `schedule_id`, so the apps can say which chat or scheduled job it belongs to.
  It also carries `categories`, the nonempty array of every applicable permission category in catalog
  order (the same array `approval_requested` events carry); the single `category` is the most specific
  one, kept for older readers.
- List rows, decision responses and approval_requested events may include
  an optional ask_reason of "tainted". It describes the gate snapshot only:
  without outside content the step would otherwise have been allowed.
  Explicit Ask, Block and steps that always ask get no hint. Missing or unknown
  reasons show nothing. View permissions opens Settings → Permissions without
  changing any choice. A page request names its site and keeps the full address
  on the card; a notification still cannot allow it.
