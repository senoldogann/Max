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
    Conversation taint (task 319): a Go run yields each tool call to the run stream before it runs the
    handler, and the stream marks the conversation for a tainting call (`web_fetch`, `web_search`) before
    it reads the next event, so the mark lands before the result reaches the model. Wrapping the Go
    registry like the Claude one (task 358) is still open: `public_go_tools` is the one place that builds
    the Go registry, and a wrapped handler is what a Go call runs (tested).
    An isolated public browser profile is a separate follow-up, subject to independent review.
  - Default: `claude-subscription` (owner's decision). A schedule runs on the configured provider: creating
    or updating one pinned to another provider is refused, and a body that omits the provider gets the
    configured one. No other providers until the owner asks.

## Fast desktop provider (planned, task 699)

The owner agreed to a cloud model seeing screen text and proposing Mac actions.
This is a design decision, not a transfer or a grant to any existing adapter.
**No Fast provider is enabled.** The ordinary Go registry remains public search and
fetch only. Never add desktop to `public_go_tools`, reinterpret CLI output as actions,
reuse subscription access as API access or switch providers on a failure.

A candidate must be explicitly configured and independently reviewed for this
destination, streaming protocol, run isolation, approval behavior and data handling.
It must expose one ordered output stream with an unambiguous end reason and support
cancellation. A model name or an API-compatible endpoint is not eligibility. A future
Go adapter would need its own approved contract change and a separate, restricted
registry. Until a candidate qualifies, [Fast](desktop.md#fast-desktop-planned-task-699)
stays unavailable.

Bind the owner's choice to one chat and the exact endpoint, provider, model and
disclosure revision. A changed destination or model needs fresh consent. Check this
binding at acceptance, queue claim, before each outbound request and before input.
Missing consent, key, permission or capability stops the Fast request with a reason,
not a fallback. Resolve an API key only from the Mac Keychain, never on the phone.

Send the minimum for that task: the owner's current request, the restricted step
schema and the necessary, bounded text from that window and verified step results.
Screen text can be sensitive even after known secrets and protected fields are
excluded. Keep the untrusted-data fence and mark the conversation **before** the
model sees a view. No unrelated history, attachments, SOUL, MEMORY, connector
records, credentials, other windows or Live frames. Text consent does not cover
images. Do not log request or response bodies, headers, screen text or raw provider
errors, including on failure. Use the existing redacted [tool steps](agent/tool-steps.md)
and timings, not raw lines, for diagnostics.

### Choose by time to a usable step

The lead runs the comparison on an isolated Mac after the timing baseline (task 690).
Use synthetic fixtures and separately authorized access only. Time configured providers
on the same tasks, using each supported interface. A proposal-only measurement can
score a candidate without dispatching anything or sending a real screen. Report missing
adapters and incompatible protocols separately; do not score them as Fast candidates.

Start at provider invocation, including any client startup. Stop at the first **complete,
valid, in-scope** step checked against the fixture, not the first token. Also time
submission to first verified effect and to completion, including approval. Stratify
cold and warm starts; report p50/p95, invalid proposals, timeouts and success counts.
Among eligible models passing the [safety checks](agent/runs.md#fast-desktop-turn-planned-task-699)
and [desktop comparison](desktop.md#acceptance-on-an-isolated-mac-planned-no-results-yet),
recommend the lowest first-step p50 at equal success, breaking ties by p95. If none
qualify, keep Fast off. Measurements inform the owner; they never reroute a live run.
