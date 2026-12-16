# Max design language: profile sheet

Part of [Max design language](../design.md).

## Screens and components

- **Profile sheet:** close and share circles; avatar with an edit badge; name + connection status: a green
  filled bolt and "Connected", or a muted plug and "Not connected" / "Not paired" (the reason shows once, in
  the segment below, never in the header);
  the avatar level with the close and share circles in the top row (on Schedules the right circle is the
  plus that adds a schedule, mirroring the close circle), the name and connection status
  under it, then a 44 pt glass capsule segmented bar with 6 icon segments, every glyph in `textPrimary` and the
  selected one on a 36 pt `surfaceMuted` capsule inside the glass. Each segment starts 16 pt under the bar. Activity: rows
  under "Today", "Yesterday" and date headers (`rowTitle`), each a bare monochrome glyph in the 40 pt
  column with its status dot (none for a chat, blue for scheduled work, destructive for failed), a
  one-line title
  with the `HH:mm` time trailing, and up to two lines saying which side chat or schedule it came from and
  what Max did — never the main chat, and "Replied" only beside another action; no dividers. A run whose step was
  refused before any card carries the same refused line as the chat row, in `caption` `textSecondary` under those
  lines, so a scheduled or goal run nobody watched still says why the step did not happen. Approvals:
  the open chat's ask-first switch, "Waiting for you" cards with equal Deny (`surfaceMuted`) and Allow
  (`userBubble`) capsules, then "Approval history" rows on the background: the connector or app icon
  tile, the localized question, the site or app it touched, the source, and a status dot with "status · time". On the iPhone everything on the background (the switch's caption, the headers, the history rows) starts on the screen margin, flush with the switch card's edge; with nothing waiting and no history the segment shows the shared empty state with `shield-check`. Live view: a Browser
  and a Desktop card, each a compact `surface` row with its glyph and an "Open browser" / "Show desktop"
  capsule and an idle status; no empty picture is reserved. Show desktop streams in place, with Stop in the
  card's title row. A tap on either live
  picture, or the `maximize-2` control in its corner, opens it full screen: the picture on black, the stream's
  name and a close circle at the top, its Live age and the zoom readout at the bottom (the fit hint until the
  owner zooms, then the percent of the frame's own pixels), pinch to zoom, drag to pan, and a double tap between
  fit and 100%. Schedules
  (recurring = clock glyph, one-off = calendar glyph with a yellow clock badge and an `onBadge` clock;
  a row's `rowTitle` says when in words, "Weekdays at 09:00" ("Weekdays at 9:00 AM" in US English: every
  schedule time follows the locale's own clock, as the system time picker does), over the prompt's first line in `rowSubtitle`
  and a `caption` with the next run and a failed last run; a high-token mark (the `circle-alert` glyph in `destructive` beside a `caption` "High-token task") on a cron that can fire more often than once an hour, an on/off switch, then the 44 pt ellipsis menu
  with the risky-action mode and delete, read by VoiceOver as "Options for \<prompt\>"; tapping the words
  edits it. Above the rows, a "Pause all schedules" row — clock glyph, `rowTitle`, a switch on the right
  with the same track as a row's own — holds every schedule at once; while it is on, a `caption` under the
  title says that no schedule will start and that tasks already running keep going, and the row is not
  drawn at all while the engine does not list `scheduler_hold` in its version features. With none, a bare clock icon and one
  sentence. The one add control is a 44 pt plus (32 pt `surfaceMuted` circle, `textPrimary` glyph) at the
  trailing end of the title row, or alone on that row where the host names the screen. Creating and editing share one large sheet: a navigation bar with
  Cancel and Create or Save and no title, then the centered `sheetTitle` heading the page (it wraps, never
  truncates, at every Dynamic Type size), then `groupedSurface` cards on `groupedBackground` — the prompt,
  focused on a new schedule, and when: every day, weekdays, weekly with day chips (chosen: `userBubble`
  with `background` text; unchosen: `groupedBackground`, since `surfaceMuted` is the card's own color in
  dark mode), monthly with a day, or once with a
  date, plus a time. Never a cron, a time zone, a goal or a desktop switch; a cron made elsewhere shows
  read-only as Custom until another choice replaces it, and a custom cron that can fire more often than once an hour carries the same high-token mark in the editor's notes, with a caption saying it can use a lot of tokens), and for a stored schedule on an engine whose version features list `schedule_run_now`, two `surfaceMuted` capsules: "Run now" (play glyph) and "See run history" (clock glyph). Run now is off while the schedule is paused, blocked or under a pause-all hold; its answer shows under the cards as a caption ("Started." or "It will start when its turn comes.") or the engine's refusal. See run history opens a sheet titled "Run history" on `groupedBackground`: the runs newest first in one `groupedSurface` card, each row a status dot, the localized status ("Waiting its turn", "In progress", "Finished", "Didn’t finish") and the finish or start time trailing in `caption` `textSecondary`, with a shared empty state "No runs yet." and pull to refresh; on the Mac the sheet is 480×560.
  Soul and Memory (two stacked, compact `surface` rows, with a title, subtitle, and updated date. The
  rose and olive palettes stay in the leading glyph tiles, and the date sits at the trailing edge. Edit opens
  SOUL.md's editor directly). The
  Mac inspector's Memory panel uses the same rows, shared from MaxKit (`MemoryCardView`).
