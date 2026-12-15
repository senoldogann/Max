# Mac screen tour: findings

Task 578. `apps/scripts/mac-screen-tour.sh` walks the Mac app on CI and saves
one PNG per page, light and dark, English and Turkish; `apps.yml` uploads them
as the `mac-screen-tour` artifact. This file is what the tour is compared
against, and what is already known from the source, so the first reader of the
artifact starts from the measured numbers, not from memory.

## The reference

- `docs/design/macos.md`, section macOS: the 720 pt reading column, the 32 pt sidebar
  rows with an 18 pt glyph, 28 pt row-action capsules, the quiet `surfaceMuted`
  selection fill, the icon capsule bar at the top of the inspector, and each
  page's empty state.
- `max-assets/spec/mac-chat-mockup.html` (the Mac mockup; not in this checkout),
  and `docs/mac-design.md` for the window and column work already landed.

## Pages the tour saves

| Page | Screenshot name | What is compared |
| --- | --- | --- |
| Welcome window | `onboarding-<appearance>-<language>` | Grouped form, permissions with their status, footer buttons |
| Chat with history | `chat-history-…` | Bubbles in the 720 pt column, composer edges, status line |
| Pending approval card | `approval-card-…` | Card in the transcript, Allow/Deny capsules at 28 pt |
| Approvals inspector | `approvals-inspector-…` | Capsule bar, waiting row, actions |
| Live view inspector | `live-inspector-…` | Panel under the picture, empty state without a run |
| Activity | `activity-…` | Run rows, refresh, empty state |
| Feed | `feed-…` | Feed rows, empty state |
| Ideas | `ideas-…` | Tiles, actions under the text, empty state |
| Goals | `goals-…` | Empty state and rows |
| Schedules | `schedules-…` | List rows, empty state |
| Settings → Devices | `settings-devices-…` | Standard rows, trailing ellipsis menu |
| Settings → Permissions | `settings-permissions-…` | Grouped form, policy rows |
| Settings → Appearance | `settings-appearance-…` | Live preview beside the form |
| Menu bar panel | `menu-bar-…` | Status line, Lucide menu rows, destructive stop |

## Measured from the source (2026-12-14, `16e0ae86`)

These are the numbers the tour's screenshots have to show; each one is read
from the file named beside it, not estimated:

- Reading column 720 pt: `MaxReadableColumn.width = 720`
  (`apps/MaxKit/Sources/MaxKit/ReadableColumn.swift`), applied by Chat, Activity
  and Schedules; the composer sits in the same column.
- Sidebar destination rows 32 pt with an 18 pt glyph:
  `MacSidebarMetrics.destinationHeight` and `.iconSize` (`MacSidebar.swift`).
- Row actions 28 pt: `MacButtonStyles.swift` builds the 28 pt capsule, never
  the 44 pt iPhone circle.
- Selection: `macSidebarSelection` fills `surfaceMuted` at radius 8, never the
  accent (`MacSidebar.swift`).
- Inspector: one toolbar toggle, identifier `inspector-hide`/`inspector-show`,
  and a segmented capsule bar with `inspector-segment-approvals`,
  `-live`, `-memory` (`MacInspector.swift`, `MacRootView+Columns.swift`).

## What is not measured yet

No Mac UI test runs on this Linux VM (no Xcode), and the tour has not run on CI
at the time of writing. Type sizes, the inspector capsule bar's exact look,
selection contrast in dark mode and the empty states' composition are read from
the first `mac-screen-tour` artifact, not from this file. Add a page or a row
here for every difference the artifact shows, with the page's screenshot name,
then open the fix as its own task.
