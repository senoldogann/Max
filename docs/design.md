# Max design language

The owner's reference is Meta's Muse iOS app. Max follows its structure, type scale, spacing and icon style
closely and stays native SwiftUI on iOS 26 / macOS 26. Max never copies Muse's mascot, illustrations, name or
branding: avatar, illustrations and colors for identity are Max's own.

## Principles

- Calm, white, content-first. One accent per screen at most; color comes from content (avatar, cards, status dots).
- Everything floats: circular glass buttons in the corners, a floating capsule tab bar, rounded sheets.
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

## Screens and components

- **Unbuilt parts stay hidden.** The screens below describe the full design. Until a part works end to end, the
  apps leave it out instead of showing a placeholder or a dead control. Hidden today: the Library tab and sidebar
  row, "Create space", the settings rows other than Devices, Permissions and Appearance, the profile's share circle
  and edit badge, and the composer's `plus`. Each comes back with its working screen.
