# Max design language: goals

Part of [Max design language](../design.md).

## Screens and components

- **Goals:** `screenTitle`; sections "Tracking" (green dot) and "Goals" (blue dot), titles in `textPrimary`;
  rows = square checkbox (24 pt, radius 6, 1.5 pt stroke) + `rowTitle` + `rowSubtitle` + trailing `ellipsis-vertical`
  (20 pt, `textSecondary`); the checkbox and the menu each answer to a 44 pt square without moving off the margins.
  The menu can discuss the goal in Chat (an editable, unsent title and progress draft appended to existing
  text), mark it done or undo completion, add a subgoal, edit it, or delete it. A subgoal can be detached
  without deleting it. Subgoals are indented under parents, preserving order among siblings. A completed
  parent with unfinished descendants stays visible until the whole branch is done. Completed branches sit
  in a collapsed "Completed · n" section with a `chevron-right` that turns 90° when open.
  A divider closes every section. "Create a goal" lists 56 pt category rows: the category glyph in
  `textSecondary`, the label in `body`, a trailing `plus`. The create and edit sheet is a medium sheet: the title
  field and a muted card with the category menu and the tracking switch, then Cancel and Save as equal capsules.
