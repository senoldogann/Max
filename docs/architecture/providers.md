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
  - `opencode-go`: OpenAI-compatible Chat Completions. Interactive chats can search the web with
    Max's `web_search` and read public web text with Max's read-only `web_fetch` tool, the same
    tools the Claude runs get. Max sends a standalone prompt and
    the current owner message, not the conversation transcript, SOUL.md, MEMORY.md, or
    connected-account context. A follow-up must restate any details Go needs from an
    earlier message. A public web result returns inside the existing untrusted content fence. No browser profile or signed-in session is opened. Schedules use their
    configured prompt without tools; private engine text jobs do not run on this provider.
    Publicly reachable is a network-access boundary, not a guarantee that the content is
    non-secret. Do not paste sensitive text or private access links into the current request:
    it is sent to the model as written, and Max does not detect every credential-bearing URL.
    Shell, local files, memory, desktop, browser actions and connectors are not available.
    It keeps its own configured model and never takes a run's Claude choice.
    Conversation taint (tasks 319 and 358): `public_go_tools` is the one place that builds the Go registry, and
    it wraps it with the same conversation-taint wrapper as the Claude registry, so a tainting call (`web_fetch`,
    `web_search`) marks the conversation before its result reaches the model, and a `web_fetch` chosen after a page
    was read asks as a send. A wrapped handler is what a Go call runs (tested). The run stream still marks the
    conversation on a tainting call it reports, except `web_fetch`, whose mark belongs to the wrapper so a clean
    conversation's first fetch stays passive.
    An isolated public browser profile is a separate follow-up, subject to independent review.
  - Default: `claude-subscription` (owner's decision). A schedule runs on the configured provider: creating
    or updating one pinned to another provider is refused, and a body that omits the provider gets the
    configured one. No other providers until the owner asks.
