# Max design language: settings

Part of [Max design language](../design.md).

## Screens and components

- **Settings:** sheet with a `groupedBackground` page, a centered title and a plain close icon;
  `groupedSurface` cards 24 pt apart, 52 pt rows (at least the 44 pt touch
  target; a row with a subtitle adds 8 pt above and below), a 24 pt leading outline icon with a 12 pt gap, so labels
  start 52 pt from the card's edge, a `body` label, and a 20 pt `textSecondary` `chevron-right` on rows that push a
  page (a row that opens a sheet has none). Dividers are hairlines inset 16 pt on both sides. A destructive action
  is its own one-row card a section below, its label in `destructiveText`. Settings ends with the report card and,
  while the engine is connected, that destructive "Stop everything" card: it asks in an alert first, then stops
  every run and says in a `caption` footer how many tasks it stopped or that nothing was running; schedules keep
  their own on/off state, so the hold above is what stops future starts. Notes about a card are `caption` footers
  under it, inset 16 pt. The system navigation bar stays hidden on the root and on every pushed page; the same
  header (centered title, one 44 pt button: close on the root, back on a pushed page) is pinned above the scroll
  view, so the top inset never changes during a push or pop and the header never scrolls away. The header has no
  fill of its own: each page softens its top edge, as under the main chrome. The problem-report sheet wears the
  same header, titled like the row that opens it, with a full-width 52 pt Send capsule at the bottom.
  Appearance is the shared screen of [Chat themes and appearance settings](themes.md): phone-shaped live preview (avatar at 60% of header size, two
  assistant and two owner bubbles, composer mock), a horizontal swatch row with a ring on the selected
  swatch, an avatar size pop-up row and background swatches, and System/Light/Dark checkmark rows without icons.
  Permissions lists the policy rows (category title over a one-line description, the choice in a pop-up), one
  footer that explains Default, then the grants with a status word beside a colored dot (green granted,
  destructive not granted, no dot when not asked). Once an "always allow this site" rule exists, an
  "Always allowed sites" section between them lists each exact `scheme://host` with a Remove button and a
  footer saying subdomains and the other scheme still ask; with no rule stored the section is absent.
  Approvals lists the past decisions on their own, newest first, in one grouped card: the connector or
  app icon tile, the localized question, the site or app it touched, and a status dot with
  "status · time"; it decides nothing, and the waiting approvals stay in the profile segment (the
  inspector on the Mac).
  Notifications keeps the Daily Ideas switch in its own card under the push switches, shared by the Mac and iPhone.
  The card appears only when the engine supports it. The switch reflects the engine’s saved setting and does not
  change approvals or scheduled notifications.
  Dictation lists the languages this iPhone's Speech models dictate in, each named in its own language, with an
  accent check on the current one, and a footer saying the speech becomes text on the device. The list is the
  device's own, so it is longer than the Mac's two-language picker; the choice is stored per device.
  About is one card of value rows without icons or chevrons: the app's version and build, then the version of
  Max on the Mac, which reads "Not available" while no engine answers.
