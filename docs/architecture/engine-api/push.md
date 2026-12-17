# Max architecture: engine and API: push

Part of [Max architecture: engine and API](../engine-api.md). The app half of
the contract is [Background updates](../apps/background-updates.md).

**Status: draft (task 407, part 1).** This note is reviewed before any of it is
built. It keeps to what exists today plus the background push type; the build
is one slice of at most 400 lines. The Live Activity pushes are task 617's
work (the stack #607, #626, #627, #679, #684, #691, #694, #699, plus #697 for
the widget), with their own payloads, tokens and routes; nothing here
redesigns them.

## What exists

The engine sends alert pushes over APNs HTTP/2 (`engine/src/maxd/notify/`):
payloads are pure functions (`payloads.py`), the sender signs a provider
token with the owner's `.p8` key from the Keychain and logs status and reason
only (`sender.py`, `token.py`), and the notifier turns approval, secret-card
and run events into one push per paired device (`notifier.py`). A device
registers its APNs token and its environment, `sandbox` or `production`, with
`PUT /v1/devices/me/push-token`; the token lives on the device row and is
cleared from every other row in the same transaction, so a re-paired phone
gets each push once (`store/tokens.py`). A token Apple reports unregistered
(410) is forgotten. Pushes stay off until the key id, team id and topic are
set and the key is stored; a missing or unusable key logs one `push_disabled`
line and sends nothing. Every payload carries a `kind` the client decodes
without guessing, fixed localized titles, and no content beyond a cut summary
where the alert itself needs one. #720 (on #718 and #704) puts `aps.badge`,
the needs-you count, on every push; secret cards count exactly as the
needs-you list (#704) counts them. The shared API version stays 3: nothing
here adds a required response field, and every new value below is read openly
by the apps with a fallback, as the open-response-fields rule requires.

## Delivery receipts

Every non-Live-Activity push carries a fresh UUID `push_id` in its payload and
the same value as the `apns-id` request header. When APNs accepts the push
(200), the engine logs one `push_sent` line with `apns_id`, `kind` and
`push_type`; it never logs the device token or the payload. Tapping the
notification body makes the app log `push_opened apns_id=<id>` from that
payload, for both the Mac and iOS apps. Local notifications and malformed ids
echo nothing. The two lines share the same UUID, so delivery and open can be
matched without carrying any owner content.

## The background push type

One sender, one new `apns-push-type`. The sender's headers gain the push type
and priority from the payload kind instead of hard-coding `alert` and `10`;
everything else (provider token, per-device environment host, retry on 429
and 5xx, one refresh on a token reason, 410 forgets the token) is shared and
unchanged. The topic stays the bundle id.

| Kind | `apns-push-type` | Priority | When |
| --- | --- | --- | --- |
| Alert | `alert` | 10 | as today |
| Background | `background` | 5 | a reply lands, an approval or secret card
| | | | starts or settles, a run ends |

## Background payloads

Pure builders beside the alert builders in `payloads.py`, one per event, each
returning exactly:

```json
{
  "aps": { "content-available": 1, "badge": 2 },
  "kind": "background",
  "event": "reply" | "approval" | "secret_request" | "run_ended",
  "conversation_id": "…",
  "approval_id": "…",
  "run_id": "…"
}
```

Only the ids the event has are present. No alert, no sound, no summary, no
title: there is nothing to show and nothing to leak. `badge` is the same
needs-you count #720 already puts on alert pushes, at send time, so the
badge is right even when the app never wakes. The collapse id is the
conversation id (or the approval id when there is no conversation), so a
burst in one chat collapses to the newest wake-up instead of spending the
silent-push budget; the expiration is short, because a wake-up that arrives
an hour late refreshes nothing the next open would not. A background push
never replaces the alert for the same event, and a failed or throttled one
is logged by status and reason only and otherwise ignored: no retry beyond
the sender's own, no state depends on delivery. No new token kind and no new
route: the background push goes to the device token that already exists.

## Tests the slice owes

- Engine, with a fake APNs sender as today: every background payload
  builder's exact shape, the badge count at send time, collapse and
  expiration, and the sender's headers per push type. A payload test pins
  that no content field can appear: the builders take ids and enums, not
  text.
- What only the owner's iPhone can check is named in the slice PR, not
  claimed from CI: Background App Refresh listed for Max in iOS Settings,
  and a reply that arrived while the app was closed on screen at once when
  it opens.
