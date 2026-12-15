# Max design language: states

Part of [Max design language](../design.md).

## Screens and components

- **States** (`MaxStateView`, `MaxInlineError` in MaxKit; every screen on both platforms uses them):
  - A full-area state (nothing to show yet, or a load that failed with nothing on screen) sits 48 pt below the
    screen title, centered, at most 320 pt wide: a 56 pt `surfaceMuted` circle with a 24 pt `textSecondary` icon,
    16 pt, the title in `rowTitle` (no period), 6 pt, one or two sentences in `rowSubtitle` `textSecondary`, and at
    most one action 20 pt below as a 44 pt `surfaceMuted` capsule with a `namePill` label. While the action runs,
    a spinner replaces its label and the button is disabled. Empty states use the screen's own icon; failures use
    `circle-alert`.
  - A failure that keeps rows on screen is one `MaxInlineError` directly under the screen title: a 16 pt
    `destructive` `circle-alert`, the sentence in `caption` `textSecondary`, and a "Try again" text button 44 pt
    tall, on a `surfaceMuted` rounded rectangle. Never at the bottom of a long list.
  - On a grouped settings page the circle, the capsule and the inline error take `groupedSurface` instead of
    `surfaceMuted` (`maxStateFill` in the environment), since `surfaceMuted` is the page's own color in light mode.
  - The Mac connection screens are the one variant (`hero` / `actionStyle` on `MaxStateView`, task 665): the
    not-running screen puts the sleeping mascot (96 pt, `state-avatar`) where the icon circle sits, and its
    "Try again" is a filled accent pill with the on-accent label; the needs-update screen keeps its icon and
    takes the same filled pill. Every other state keeps the icon and the muted capsule, so the avatar still
    means Max itself is asleep.
  - The words come from `ownerFacingErrorText(for:)`: what happened and what to do, never a process name, a status
    code or a response body. Error text is never `destructive`; red is only for the glyph and destructive actions.
