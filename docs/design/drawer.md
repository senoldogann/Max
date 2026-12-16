# Max design language: drawer

Part of [Max design language](../design.md).

## Screens and components

- **Drawer (menu):** slides in from the left, with the chat at the right edge. Title = assistant name
  (22 semibold, `profileName`), 16 pt below the status bar; the five tabs as rows at least 40 pt tall in a 44 pt
  touch target, growing with Dynamic Type, under "TABS", the current one in a `surfaceMuted` capsule that overhangs the row content by 10 pt on both sides
  (the side margin sits inside the scroll view, so nothing clips it; the reference repeats the tabs here); "Create
  space" with a `textSecondary` paragraph; CHANNELS, which shows nothing until a channel exists; SIDE CHATS, which
  lists the conversations other than the open one, newest activity first: a 20 pt `textSecondary` `message-circle`,
  then `display_title` (or "New chat") in `body` over a one-line `textSecondary` preview, each at least 52 pt tall,
  its text starting at the 56 pt label inset, then a fixed 16 pt trailing slot: a 12 pt `textSecondary` `clock-3`
  for a schedule's home chat (VoiceOver reads the row as scheduled work), empty for every other row, so every
  title is cut at the same place; a row opens that chat and closes the drawer, a swipe left reveals
  Delete, and a long press offers Rename (a new title, 1 to 120 characters, saved with `PATCH`) and Delete chat.
  Delete is a `destructive` capsule at the row's trailing end: the row keeps its leading edge and gives up to 88 pt
  to the action, so its one-line text is cut at the trailing end and never clipped at the left, and the capsule's
  label shows once the swipe settles.
  The swipe locks to the first movement's direction, so a vertical drag stays the drawer's scroll, and its
  touch-up never opens the chat; VoiceOver offers Delete chat as a row action. Deleting asks first in an alert
  ("Delete this chat?" naming the chat, Cancel, then a destructive Delete) and then sends `DELETE`; a chat still working is refused and the failure line says to stop it first.
  The caption "Chats you start will show up here." stays when there are none; while the Mac cannot be reached
  the caption says the chats come back with the connection, and search and compose are dimmed and disabled.
  The upper part scrolls when the list grows, so the footer stays. Footer: settings circle, search capsule,
  compose circle, one family in one glass container: the capsule wears the circles' glass. The capsule is a real field: it filters the list through
  the engine's `query` 250 ms after a keystroke, and an empty field restores the whole list. The compose circle starts
  a new conversation, shows it in Chat and closes the drawer. Sections are 24 pt apart, and every row icon sits in the
  same 32 pt column, so labels line up at 56 pt. The panel's shadow is on its background only, never on its content.
  The drawer covers 84% of the screen and the live screen slides right by that width, keeps a 24 pt corner radius,
  and takes a black scrim (`scrim`: 16% in light mode, 50% in dark mode, where a light dim is lost on the black
  chat) — never a grey blur. While the drawer is open the live screen's floating chrome (the top circles, the
  avatar and its pill, the composer) fades out, so only the dimmed content strip shows; tapping it closes the
  drawer, and VoiceOver reads it as the "Close the menu" button. A drag from the left screen edge (the first
  20 pt) also opens it and follows the finger, settling past a third of its width or on a flick and springing
  back short of that; a leftward drag on the visible strip closes it the same way. Only an edge start opens
  it, so the reply swipe and scrolling card rows keep their touches, and a panel drag never closes it, so
  swipe-to-delete keeps its rows. Reduce Motion snaps with no follow; VoiceOver keeps the button and escape.
  The Mac rail is always visible, so the Mac has no such gesture.
