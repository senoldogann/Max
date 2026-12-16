# Mac screen tour: findings

Task 578. `apps/scripts/mac-screen-tour.sh` walks the Mac app on CI and saves
one PNG per page, light and dark, English and Turkish; `apps.yml` uploads them
as the `mac-screen-tour` artifact. This file is what the tour is compared
against, and what is already known from the source, so the first reader of the
artifact starts from the measured numbers, not from memory.

## The reference

- `docs/design/macos.md`, section macOS: the 720 pt reading column, the 84 pt icon
  rail with 24 pt glyphs on a 44 pt `surfaceMuted` selection circle, 28 pt
  row-action capsules, the icon capsule bar at the top of the inspector, and
  each page's empty state.
- `max-assets/spec/mac-chat-mockup.html` (the Mac mockup; not in this checkout),
  and `docs/mac-design.md` for the window and column work already landed.

## Pages the tour saves

| Page | Screenshot name | What is compared |
| --- | --- | --- |
| Welcome window | `onboarding-<appearance>-<language>` | Grouped form, permissions with their status, footer buttons |
| Chat with history | `chat-history-…` | Bubbles in the 720 pt column, composer edges, status line |
| Chats panel | `chats-panel-…` | 340 pt popover, "Search chats" field, chat rows, New chat at the foot |
| Pending approval card | `approval-card-…` | Card in the transcript, Allow/Deny capsules at 28 pt |
| Activity inspector | `activity-inspector-…` | Run rows and the schedules summary in the inspector |
| Approvals inspector | `approvals-inspector-…` | Capsule bar, waiting row, actions |
| Live view inspector | `live-inspector-…` | Panel under the picture, empty state without a run |
| Soul and Memory inspector | `memory-inspector-…` | The two image cards stacked in the inspector column |
| Activity | `activity-…` | Run rows, refresh, empty state |
| Feed | `feed-…` | Feed rows, empty state |
| Ideas | `ideas-…` | Tiles, actions under the text, empty state |
| Goals | `goals-…` | Empty state and rows |
| Schedules | `schedules-…` | List rows, empty state |
| Settings → Devices | `settings-devices-…` | Standard rows, trailing ellipsis menu |
| Settings → Permissions | `settings-permissions-…` | Grouped form, policy rows |
| Settings → Appearance | `settings-appearance-…` | Live preview beside the form |
| Menu bar panel | `menu-bar-…` | Status line, Lucide menu rows, destructive stop |

## Measured from the source (2026-12-15, `origin/main`)

These are the numbers the tour's screenshots have to show; each one is read
from the file named beside it, not estimated:

- Reading column 720 pt: `MaxTheme.Spacing.chatColumnWidth = 720`
  (`apps/MaxKit/Sources/MaxKit/MaxTheme+MacFrame.swift`), reached through
  `MaxReadableColumn.width` (`ReadableColumn.swift`); the composer sits in the
  same column. Content pages use the 900 pt `pageColumnWidth`.
- Icon rail 84 pt with 24 pt glyphs: `MaxTheme.Spacing.railWidth = 84` and
  `.railIconSize = rowIconSize = 24` (`MaxTheme+MacFrame.swift`, `MaxTheme.swift`),
  drawn by `MacRail.swift`; the avatar is capped at 56 pt (`.railAvatarSize`).
- Row actions 28 pt: `MacButtonStyles.swift` builds the 28 pt capsule, never
  the 44 pt iPhone circle.
- Selection: the selected rail glyph sits on a 44 pt `surfaceMuted` circle
  (`.railSelectionSize`), never the accent (`MacRail.swift`).
- Inspector: 420 pt (`.inspectorWidth`), one floating toggle with identifier
  `inspector-hide`/`inspector-show`, and a segmented capsule bar with four
  segments, `inspector-segment-activity`, `-approvals`, `-live` and `-memory`
  (`MacInspector.swift`).

## What is not measured yet

No Mac UI test runs on this Linux VM (no Xcode), and the tour has not run on CI
at the time of writing. Type sizes, the inspector capsule bar's exact look,
selection contrast in dark mode and the empty states' composition are read from
the first `mac-screen-tour` artifact, not from this file. Add a page or a row
here for every difference the artifact shows, with the page's screenshot name,
then open the fix as its own task.
