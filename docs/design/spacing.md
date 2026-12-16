# Max design language: spacing

Part of [Max design language](../design.md).

## Spacing, radius, size

- Screen side margin 16; list row vertical padding 14; gap between sections 32.
- Radius: chat bubble 22, grouped card 24, sheet 32, image card 24, capsule controls fully rounded.
- Plain corner buttons and the avatar sit over a tight top safe-area bar (`safeAreaBar`, which is what makes the
  scroll view draw its soft edge under them; a plain inset does not), not in `ToolbarItem` placements: the
  system toolbar clips the 80 pt avatar to its bar height and draws its glass capsule behind the circles, which
  shows a second ring. The bar holds only clear space of the chrome's height and the chrome is an overlay at the
  same place, because the bar's container clips what draws above it, and the avatar's jumps and rings do.
  Chrome, sheet and drawer icons keep 44 pt targets without visible discs. The drawer casts a soft shadow to its right,
  on its background only (opacity 0.12, radius 16, x 6). Never use glass for bubbles or cards.
- Avatar: the transparent elf, 80 pt square at the top center of every main screen. The elf is never clipped: a
  jump, a ring or a sparkle draws past the square (framing in `docs/avatar-motion.md`). The name pill tucks 4 pt
  under the square, below the elf's feet, so it never covers the elf.
- Bottom tab bar: the system `TabView` (iOS 26 already draws it as a floating glass capsule) with the icon-only tabs
  (4 while Library is hidden) and `.tabBarMinimizeBehavior(.never)`. No custom tab bar, and the live screen is never
  clipped at its own bounds, so the capsule keeps its full height above the home indicator. The tab view's tint is
  for the tab glyphs; every button inside a tab has an explicit style.
- Main list screens (Feed, Ideas, Goals) share one frame in MaxKit: `MaxScreenScroll` (full-width column, side
  margin, 32 pt between sections, soft scroll edges at the top and under the tab bar, pull to refresh) and
  `MaxScreenHeader` (the `screenTitle` in a row at least 44 pt tall with an optional trailing control), so the title
  sits at the same height on every tab.
- Capsule buttons: `MaxPrimaryCapsuleStyle` (prominent glass tinted with the chat theme's accent, its glyph
  color on it, for the one main action)
  and `MaxSecondaryCapsuleStyle` (`textPrimary` on plain glass, for everything beside it); both at least 44 pt
  tall, `namePill` labels, 20 pt side padding, dimmed while pressed or disabled. Two side by side are equal width.
- Row icon column: 24 pt icon in a 40 pt column; in the drawer a 32 pt column with an 8 pt gap, so every label
  starts 56 pt from the left edge. Leading list avatars are 56 pt circles.

## Widgets and system-hosted surfaces

System-hosted surfaces (Home and Lock Screen widgets, Notification Center widgets, Control Center controls)
use the system's own Liquid Glass: widgets through `containerBackground`, controls through the system
material, never a painted imitation.
That is the one exception to "never use glass for bubbles or cards" above; in-app cards stay opaque. Widget
text sits on a scrim at 4.5:1 or better against a bright or busy wallpaper, and with Reduce Transparency the
surface falls back to the opaque card color. Widgets show fixed state words and counts only, never task text.
