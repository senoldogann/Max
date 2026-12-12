# Max architecture: providers

- **Providers:**
  - `claude-subscription`: the unmodified Claude Code CLI signed in with the owner's own plan, personal use on the
    owner's Mac only. A used-up 5-hour or weekly window fails the run with that reason and a push; nothing silently
    switches provider.
  - `claude-api` (**planned, not built**): Messages API with prompt caching and the owner's Console key. The
    name exists in the schedule and store schemas and in MaxKit, but settings refuse it as the configured
    provider and no Messages API provider runs today.
  - `opencode-go`: OpenAI-compatible Chat Completions, **chat only** (owner's decision): it streams chat
    replies and runs with no tools and no approval gate, so it cannot act on the Mac. Tool calls for it are
    not built.
  - Default: `claude-subscription` (owner's decision). A schedule runs on the configured provider: creating
    or updating one pinned to another provider is refused, and a body that omits the provider gets the
    configured one. No other providers until the owner asks.
