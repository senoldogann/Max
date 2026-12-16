# Max design language

The owner's reference is Meta's Muse iOS app. Max follows its structure, type scale, spacing and icon style
closely and stays native SwiftUI on iOS 26 / macOS 26. Max never copies Muse's mascot, illustrations, name or
branding: avatar, illustrations and colors for identity are Max's own.

## Principles

- Calm, white, content-first. One accent per screen at most; color comes from content (avatar, cards, status dots).
- Everything floats: circular glass buttons in the corners, a floating capsule tab bar, rounded sheets.
- Liquid Glass is the navigation and control layer, never the content: every floating control — the chat
  corner circles (menu, more, invite), the avatar name pill, the composer capsule and its buttons, sheet
  and drawer corner circles, the drawer's floating controls, segmented pickers and the toolbar buttons in
  Profile and Settings, the floating "jump to end" circle, and the live mini player's controls; on the Mac
  the icon rail, the floating pills, the inspector toggle and header controls, and the window toolbar
  items — wears glass from the one shared MaxKit dress (`maxGlassSurface`, `MaxGlassContainer`,
  `maxProminentGlassSurface` in `MaxGlassSurface.swift`), never hand-rolled in a screen. The one primary
  action is prominent glass tinted with the chat theme's accent, its label in the ink chosen for that
  accent. Neighbouring glass controls sit in one `GlassEffectContainer`, so they blend and morph instead
  of stacking. Content stays non-glass: bubbles, cards, list rows and sheets' bodies. Reduce Transparency
  and Increase Contrast fall back to the opaque raised surface (one `surface` fill, a hairline border, a
  soft shadow), so text and icons keep 4.5:1 in light and dark over anything that scrolls underneath;
  every control stays at least 44 pt. The tab bar is already system glass; leave it.
- Bold monochrome outline icons only, one stroke weight everywhere. Icons are bare: no tile or circle
  behind a row, card or state icon, and no colored glyphs. Status shows only as a small dot or badge;
  one accent per screen, for the main action.
- System font (SF Pro, Dynamic Type). Monospace (SF Mono) only for metadata: dates, codes, card subtitles.
- No emoji in UI chrome.
- One place per thing. A piece of information or a control shows in one place at a time. It moves elsewhere
  only while its own place is out of sight. For example, the Approvals segment lists the approvals whose chat
  card is not on screen; the rail's status dot shows on pages where the status pill is hidden. Before adding a
  second copy, remove or reuse the first.
- Simple, and never at the cost of use. Usability, accessibility (VoiceOver labels, Dynamic Type, contrast,
  Reduce Motion, keyboard on the Mac), speed and performance come before looks. A visual idea that loses any of
  them is changed until it does not.

One file per area; a feature changes only its own file.

## Parts

- [Color tokens](design/color.md): colors, section dots and the switch.
- [Chat themes](design/themes.md): chat themes and appearance settings.
- [Type scale](design/type.md): text styles and line height.
- [Spacing](design/spacing.md): spacing, radius and size.
- [Icons](design/icons.md): the icon set and its use.
- [Main chrome](design/chrome.md): the corner buttons, avatar and name pill.
- [Chat](design/chat.md): bubbles, the composer and chat cards.
- [Result cards](design/result-cards.md): product and result cards under a reply.
- [Drawer](design/drawer.md): the drawer (menu).
- [Goals](design/goals.md): the Goals screen and its editor.
- [Ideas and feed](design/feed.md): the Ideas and Feed screens.
- [Library](design/library.md): the Library screen.
- [Profile sheet](design/profile.md): the profile sheet and its segments.
- [Settings](design/settings.md): the Settings sheet.
- [Documents and dark sheets](design/documents.md): the SOUL.md and MEMORY.md viewer and dark sheets.
- [States](design/states.md): empty, failure and offline states.
- [macOS](design/macos.md): the Mac frame, Settings, onboarding and the menu bar item.
- [Mac redesign](mac-design.md): the Mac window screen by screen, and which redesign steps are built.

## Screens and components

- **Unbuilt parts stay hidden.** The screens below describe the full design. Until a part works end to end, the
  apps leave it out instead of showing a placeholder or a dead control. Hidden today: the Library tab and sidebar
  row, "Create space", the profile's share circle and avatar edit badge, the Mac command
  palette, the Mac settings card and the Mac onboarding card. Each comes back with its working screen. The built
  settings rows are the ones in `SettingsCatalog` plus the Mac-only sections in `docs/mac-design.md`; a row behind
  an optional engine route is listed only while the engine lists that feature.

## Notification copy

- Every notification is worded in the owner's language. The engine's English debug summary and diagnostics never
  reach a notification; a failure shows the localized reason instead.
- The title says what needs the owner or what finished; the body carries the one detail that decides the next
  action. An approval's title is "Max is waiting for you" and its body is the localized approval question. A
  finished scheduled run's title is the run's prompt (or "Scheduled work" when none is left) and its body is the
  run's reply, "Finished." when it left none, or the localized error. A pairing request's title names the device
  ("Pair “\<device\>”?") and its body says where to answer.
- A notice about the owner's own words quotes them, capped at a 120-character excerpt, so the owner can write
  them again.
- One notification per event: a decided approval's notification comes down, a failed post does not retry as a
  second banner, and work that finishes in the chat already on screen refreshes that chat instead of banner-ing.
