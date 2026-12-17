# Max design language: icons

Part of [Max design language](../design.md).

## Icons

- Lucide outline icons (ISC license), shipped as template SVG assets in the asset catalog, rendered at 24 pt with
  stroke 2.25. `apps/scripts/regenerate-lucide-icons.py [width]` rewrites the stroke width of every SVG
  in the catalog (asset names never change) and fails if an SVG has none. Icons are bare and monochrome:
  `textPrimary`, or `textSecondary` in a secondary row, in the 40 pt row column where a tile used to sit;
  no tile or circle behind them, and status only as the small dot badged at the glyph's corner. Icons are
  decorative to VoiceOver (`MaxIcon.image`), never read by asset name; a
  control whose only content is an icon carries a spoken label. Use SF Symbols only where Lucide has no match. Never mix filled and outline icons in one view;
  the only filled glyphs are status badges (the profile's connected bolt, `zap-filled`) and the heart and
  speech glyphs on the Soul and Memory cards (white at 50% opacity, the Lucide paths filled in code assets
  `heart-filled` and `message-circle-filled`).
- Mapping used in the reference screens:
  - Tab bar: `message-circle` (chat), `newspaper` (feed), `lightbulb` (ideas), `square-check` (goals),
    `shapes` (library).
  - Profile segments: `list` (activity), `shield-check` (approvals), `monitor` (live view), `clock-3` (schedules),
    `fingerprint` (soul and memory).
  - Activity rows: `message-circle` (chat, no dot), `clock-3` (scheduled work, `statusBlue` dot),
    `circle-alert` (failed and interrupted runs, `destructive` dot); the glyph itself is monochrome.
    On the Mac, Activity is its own rail icon (`list`).
  - Feed rows: `clock` in `textPrimary` with a status dot (green done, destructive failed, amber
    interrupted, none for an unknown status). Ideas can show an emoji as content, not chrome. Without an emoji,
    Ideas rows follow Activity: every kind the engine names
    draws its own glyph, `message-circle` in `textSecondary` with no dot for a chat idea and `clock-3` in
    `textPrimary` with a `statusBlue` dot for a schedule idea; a kind this build does not know draws
    `ellipsis` in `textSecondary` with no dot. "New ideas": `refresh-cw`. Goal row options: `ellipsis-vertical`.
  - Menu bar status: `circle-dot` (idle), `zap` (working), `bell` (needs you), `circle-alert` (not running);
    in the panel the glyph is monochrome with its status dot (green, blue, amber, destructive).
    Menu rows: `app-window` (Open Max), `panel-right` (Show live view).
  - Settings: `plug` (connectors), `smartphone` (devices), `vibrate` (shake to report),
    `message-square-warning` (report a problem), `wallet`, `key-round` (credentials), `hand` (permissions),
    `message-circle` (channels), `bell`, `brush` (appearance), `globe` (browser), `scan-face` (app lock),
    `alarm-clock` (alarms), `user-plus` (invite), `lock` (data controls), `info` (about), `chevron-right`,
    `list-checks` (Mac setup), `chevrons-up-down` (a choice row's pop-up on the phone).
  - Goal categories: `heart`, `users`, `dollar-sign`, `building-2`, `palette`, `laptop`, `circle-dot`.
  - Chrome: `menu`, `ellipsis`, `x`, `share`, `copy` (the Mac bubble hover action), `pencil`, `plus`, `mic`, `camera`, `paperclip`, `circle-play`,
    `settings`, `square-pen`, `sliders-horizontal`, `maximize-2`, `chevron-left` (settings back),
    `chevron-down` (collapse the document viewer),
    `panel-right` (Mac inspector), `text-align-start` (the iPhone chrome's drawer button: staggered lines).
  - Result cards without a picture (task 882): `shopping-bag` (product), `map-pin` (place), `globe` (link).
  - Office file row (task 915): `file-text` (Word), `file-spreadsheet` (Excel), `presentation`
    (PowerPoint), bare at 20 pt Mac / 22 pt iPhone; trailing `copy`, `check` while copied shows.
