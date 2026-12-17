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
into the App Group on status changes and background wake-ups; the
timeline reloads once when the snapshot turns stale, never polls.

## Owner step: the App Group capability

Before a signed build can use the group, the owner enables App
Groups for the app id `dev.senoldogan.max.widgets` in the developer
portal and adds `group.dev.senoldogan.max` to it, as for the share
extension (`docs/share-extension.md`). Until then an unsigned build
still builds and the widget reads as out of date.
