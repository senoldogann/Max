# Widgets: Max's state on the Home and Lock Screens

Task 456. The iPhone Home and Lock Screen widgets and the Mac
Notification Center widget (`apps/widgets/`, one source folder, one
extension target per platform) show Max's fixed state word and counts
only — Idle, Working, Needs you, Not running, Out of date — never
task text (owner decision, 2026-12-16). Direction B, Frosted Liquid
Prism: the system Liquid Glass container, a scrim at 4.5:1 or better
over a busy wallpaper (`WidgetScrim` in MaxKitCore, the only product
the extensions link), and the opaque card color while Reduce
Transparency is on. Medium puts the count and the Ask Max button on
one row; the Lock Screen shows the count only. Tapping needs-you
opens Approvals (the Mac inspector); Ask Max opens the composer.

The apps write a `WidgetSnapshot` (counts only, by construction)
into the App Group through `WidgetSnapshotWriter` in MaxKit, which
dedupes: a write and a timeline reload happen only when a count or
the engine state changed, plus one refresh half-way to stale so a
live app never reads as out of date. The Mac publishes from its
status poller (the runs in flight and the needs-you count behind
the Dock badge; unreachable reads as not running). The iPhone
publishes from its connection and needs-you refreshes — the same
moments the icon badge moves, plus foregrounding and the open
chat's run starting or ending — reading the runs in flight at
those moments; nothing polls for the widget. The timeline reloads
once when the snapshot turns stale, never polls. A missing App
Group or a failed save logs instead of swallowing.

Taps are deep links the apps read as `MaxDeepLink`: needs-you is
`max://show/approvals` (the phone's profile segment, the Mac
inspector panel) and Ask Max is `max://compose`, which opens the
chat with the composer focused and waits for the chat session on a
cold start. The Ask Max control (Control Center on the iPhone, the
Mac control) is a `ControlWidget` in the same extension with the
monochrome Lucide message-circle; its action is the system's
`OpenURLIntent` on the compose link, because the extension links
only MaxKitCore and an intent defined there would run outside the
app. Screenshots of the surfaces stay pending a Mac release build.

## Owner step: the App Group capability

Before a signed build can use the group, the owner enables App
Groups for the app id `dev.senoldogan.max.widgets` in the developer
portal and adds `group.dev.senoldogan.max` to it, as for the share
extension (`docs/share-extension.md`). Until then an unsigned build
still builds and the widget reads as out of date.
