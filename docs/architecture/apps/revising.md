# Max architecture: apps: revising a message

Part of [Max architecture: apps](../apps.md).

## Apps

- **Revising a message:** both apps use the shared chat timeline, so the message menu is one: a long press on
  the phone and a right click on the Mac offer "Edit" and "Ask again" on the owner's message, and "Ask again" on
  a reply. Edit puts the message's text in the composer and marks the composer as editing (a row above it says
  so and offers Cancel); sending takes the edit route and the cut transcript replaces the old turns. Ask again
  takes the regenerate route at once. Edit waits for an empty composer, so a half-typed message is never thrown
  away. The menu is offered only while the chat is idle, the engine advertises
  `message_edit` in its version features, the message reached the engine, and the chat is not read-only; the app never replays a
  revision by itself, so an ambiguous failure is left to the next load.
