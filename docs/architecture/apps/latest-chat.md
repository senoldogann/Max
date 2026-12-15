# Max architecture: apps: latest chat wins

Part of [Max architecture: apps](../apps.md).

## Apps

- **Latest chat wins:** every chat selection (an open, the cold start, a new chat, the reopen after a delete) starts
  a new generation in the chat session. A load that ends after a newer selection, including the reload after a
  reconnect, is logged and dropped: it never replaces the open chat on screen or in the disk cache, never shows its
  error there and never marks it lost, and the spinner stays until the latest selection's load ends.
