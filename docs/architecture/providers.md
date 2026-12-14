# Max architecture: providers

- **Providers:**
  - `claude-subscription`: the unmodified Claude Code CLI signed in with the owner's own plan, personal use on the
    owner's Mac only. A used-up 5-hour or weekly window fails the run with that reason and a push; nothing silently
    switches provider. Every run passes the CLI `--model` and `--effort` only when the owner chose them:
    settings hold a model (an alias such as `sonnet`, or a full model name; empty leaves the CLI's default)
    and an effort (`default`, `low`, `medium`, `high`), and one schedule may override both with `model` and
    `effort` (an empty model and `default` ask for the CLI's own choice, and both left out follow settings).
    API 3 engines that advertise `claude_model_choice` accept `PUT /v1/settings/claude` for these settings and
    `PUT /v1/schedules/{schedule_id}/claude` for schedule overrides. Both routes require the Mac’s local
    device token. The original schedule request bodies and proof hashes are unchanged. An unavailable model
    is never replaced: the run fails with the CLI's own error.
  - `claude-api` (**planned, not built**): Messages API with prompt caching and the owner's Console key. The
    name exists in the schedule and store schemas and in MaxKit, but settings refuse it as the configured
    provider and no Messages API provider runs today.
  - `opencode-go`: OpenAI-compatible Chat Completions, **chat only** (owner's decision): it streams chat
    replies and runs with no tools and no approval gate, so it cannot act on the Mac. Tool calls for it are
    not built. It keeps its own configured model and never takes a run's Claude choice.
  - Default: `claude-subscription` (owner's decision). A schedule runs on the configured provider: creating
    or updating one pinned to another provider is refused, and a body that omits the provider gets the
    configured one. No other providers until the owner asks.
