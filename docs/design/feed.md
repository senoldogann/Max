# Max design language: ideas and feed

Part of [Max design language](../design.md).

## Screens and components

- **Ideas / Feed:** `screenTitle`; rows = bare icon in the 40 pt column + `rowTitle` (two lines max) + `rowSubtitle`
  (four lines max), separated by full-width dividers; section titles at 28 semibold. Idea rows carry no inline
  buttons: the whole row is one target that switches to the chat with the idea (its title, then its why on a new
  line) in the composer, focused and not sent; a typed draft is kept, with the idea on a new line under it. A long
  press on iOS, or a right click on the Mac, offers "Hide". VoiceOver reads the title and the why, with the hint
  "Opens the chat with this idea". "New ideas"
  is a 36 pt muted capsule in a 44 pt target beside the title; while Max works on a batch, a placeholder row with a
  spinner tops the list.
