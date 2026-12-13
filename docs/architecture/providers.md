# Max architecture: providers

- **Providers:**
  - `claude-subscription`: the unmodified Claude Code CLI signed in with the owner's own plan, personal use on the
    owner's Mac only. A used-up 5-hour or weekly window fails the run with that reason and a push; nothing silently
    switches provider.
  - `claude-api` (**planned, not built**): Messages API with prompt caching and the owner's Console key. The
    name exists in the schedule and store schemas and in MaxKit, but settings refuse it as the configured
    provider and no Messages API provider runs today.
  - `opencode-go`: OpenAI-compatible Chat Completions. Interactive chats can read public
    web text with Max's existing read-only `web_fetch` tool. Max sends a standalone prompt and
    the current owner message, not the conversation transcript, SOUL.md, MEMORY.md, or
    connected-account context. A follow-up must restate any details Go needs from an
    earlier message. A public web result returns inside the existing untrusted content fence. No browser profile or signed-in session is opened. Schedules use their
    configured prompt without tools; private engine text jobs do not run on this provider.
    Publicly reachable is a network-access boundary, not a guarantee that the content is
    non-secret. Do not paste sensitive text or private access links into the current request:
    it is sent to the model as written, and Max does not detect every credential-bearing URL.
    Shell, local files, memory, desktop, browser actions and connectors are not available.
    Conversation taint (tasks 319 and 358) is not on main yet. When it lands, `web_fetch` for Go is
    marked through the same registry wrapper as for Claude: `public_go_tools` is the one place that
    builds the Go registry, and a wrapped handler is what a Go call runs (tested).
    An isolated public browser profile is a separate follow-up, subject to independent review.
  - Default: `claude-subscription` (owner's decision). A schedule runs on the configured provider: creating
    or updating one pinned to another provider is refused, and a body that omits the provider gets the
    configured one. No other providers until the owner asks.
