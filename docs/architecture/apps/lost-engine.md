# Max architecture: apps: noticing a lost engine

Part of [Max architecture: apps](../apps.md).

## Apps

- **iPhone foreground watch:** the scene's phase observer owns the current active flag.
  Cold start and a replacement chat after reconnect bind to that same flag before their
  watch starts. A reconnect that was waiting when the phase changed does not reuse an old
  root view's phase.
- **Noticing a lost engine:** while a chat is open (on the phone, while the app is in the foreground), the chat
  session polls the device-authenticated `GET /v1/version` every two seconds; two failed polls in a row, or a failed
  send, mean the engine is gone within five seconds, even while a reply streams. The public `/v1/health` route is
  never polled: it answers unpaired devices too. A lost engine leaves the chat read-only on its cached history with
  the composer off only where a message cannot wait (see [**Writing while Max is unreachable**](offline-composer.md)), keeps what is on
  screen, and puts a message that never reached an engine without the chat queue back in the composer. When the engine answers again the chat reloads its conversation without a relaunch; a token the engine
  no longer accepts asks the app to reconnect with a fresh one instead. On the Mac or iPhone, after an
  authenticated recovery on the same address and token, the root keeps the recovered chat, its open
  conversation, its draft and its pending sends. Only the other sessions are restarted. A changed
  address or token, API mismatch, or failed chat recovery still takes the existing replacement path.
  **Try again** on the same Mac while it is still unreachable keeps the existing offline chat and its draft.
  The next successful watch reloads that chat, even if it is older or has not had a message yet.
