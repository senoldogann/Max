# Max architecture: apps: background updates

Part of [Max architecture: apps](../apps.md). The engine half of the contract is
[Push](../engine-api/push.md).

**Status: draft (task 407, part 1).** This note is reviewed before any of it is
built. It changes no behaviour by itself. The build is one slice of at most
400 lines: background updates only. The Live Activity is task 617's work
(the stack #607, #626, #627, #679, #684, #691, #694, #699, plus #697 for the
widget); nothing here redesigns it, and finished-activity dismissal and
push-to-start belong there too, push-to-start later.

## Why

On the installed build the iPhone shows no Background App Refresh switch for
Max: the iOS target declares no `UIBackgroundModes` (`apps/project.yml`) and
nothing uses `BGTaskScheduler`. The app registers for alert pushes only
(`apps/ios/Push/`), so nothing refreshes while the app is closed and the
first open after a reply waits on the network. Background updates close that
gap over the one APNs path the engine already has: alert pushes exist, the
background push type is new. The payload is designed once, here and in
[Push](../engine-api/push.md).

## Background updates

- **Modes.** The iOS target declares `remote-notification` and `fetch` in
  `UIBackgroundModes` (through `apps/project.yml`, so XcodeGen keeps them).
  Those two modes are what make the Background App Refresh switch appear for
  Max in iOS Settings. No other mode is added: Max does not play audio, track
  location or hold a VoIP call in the background.
- **Wake-ups.** The engine sends a background push (`content-available`, no
  alert, no sound) when a reply lands, an approval starts or settles, a secret
  card starts or settles, or a run ends. The payload names the kind and the
  conversation or approval id and nothing else; see
  [Push](../engine-api/push.md) for the exact shape. A background push never
  replaces the alert push for the same event: the alert is what the owner
  sees, the background push only makes the next open instant.
- **What the app refreshes.** On a wake-up the app runs the same refresh a
  cold start runs, narrowed to what the payload names: the chat list, the
  named conversation's messages into its cache, and the pending-approval
  list. It writes only the cache of the pairing the push belongs to; a push
  for another pairing refreshes nothing. The work is bounded well inside the
  roughly 30 seconds iOS grants: one parallel round of reads, no retry loop,
  and the completion handler is called exactly once, with `.newData` only
  when something actually changed.
- **When the Mac is unreachable.** A wake-up whose refresh cannot reach maxd
  (the phone is off the tailnet, the Mac sleeps) ends at once with `.failed`,
  keeps the old cache untouched and shows nothing. The next foreground open
  refreshes as today. A background push is a hint, never a promise: iOS
  throttles silent pushes and may drop them, so no state may depend on one
  having arrived.
- **The badge already exists.** #720 (on #718 and #704) puts `aps.badge`,
  the needs-you count, on every push; secret cards count exactly as the
  needs-you list (#704) counts them, and this note defines no second rule.
  Background pushes carry the same `aps.badge`, so the badge stays right
  even when the app never wakes.
- **Periodic fallback.** The app registers one `BGAppRefreshTask` and
  reschedules it on every launch and every run of the task, with an earliest
  begin date a few hours out. It does the same narrowed refresh with no named
  conversation. iOS decides if and when it runs; it exists so a phone that
  missed every silent push still catches up, not as a timer anything relies
  on. If the owner turns Background App Refresh off for Max, both wake-up
  paths stop and the app behaves as today; nothing nags about it.

## The Mac counterpart

The Mac needs no new surface and no change: its menu bar status and Dock
badge already show the working and needs-you states, and a run started on
the Mac is exactly the run whose reply the phone should already hold when it
opens.

## Privacy on the Lock Screen

The rule the alert pushes already follow stays: fixed titles, no content.
Background payloads carry ids and a kind only, never reply text, prompt
text, tool input or output, an approval summary, a secret's site or any
value. There is no setting to show more. Tokens and payloads are never
logged, as today.

## Limits

- Silent pushes are throttled by iOS and budgeted by APNs; the engine sends
  at most one background push per event and collapses repeats per
  conversation, and the app treats a missed one as normal.
- Everything here depends on real pushes reaching the owner's phone: the
  APNs key stored and the device token registered (task 402). What can only
  be checked on the owner's iPhone is named in the slice PR, not claimed
  from CI: Background App Refresh listed for Max in iOS Settings, and a
  reply that arrived while the app was closed on screen at once when it
  opens.
