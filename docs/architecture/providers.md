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
    device token. Engines that advertise `claude_choice_phone` also serve the paired phone’s
    `GET`/`PUT /v1/settings/claude-choice`, which only reads and writes `claude_model` and `claude_effort` and
    refuses every other settings field. The original schedule request bodies and proof hashes are unchanged.
    An unavailable model is never replaced: the run fails with the CLI's own error.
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

- **A run without a model (task 691):** the instant provider implements the provider stream
  contract with no model at all for an admitted owner command, calling `desktop_act` over the
  run's own MCP connection. It is not a configured provider and never substitutes for one: a
  refusal or failure ends the run, and the CLI is not started in the same run — except an
  element command that names no unique element (task 697), which falls back to the CLI
  provider before any instant step runs. SOUL.md and
  MEMORY.md standing rules reach only the model, so they do not constrain this path; the
  `instant_commands` setting (default on) is its switch.

## Fast desktop provider (planned, task 699)

Start with the configured `claude-subscription` provider and existing gated MCP path.
Max now launches one CLI per run, already warm across its internal MCP turns, with no
saved session. `desktop_act` already appends a looked view/diff to the result; optimize and
measure that path, not a second look or a new transport. Use an isolated comparison build
to measure keeping the same reviewable CLI worker warm between requests. The
[CLI reference](https://code.claude.com/docs/en/cli-reference) documents streamed input,
not safe cross-run grants. Reuse across runs is a spike: no saved sessions, mixed chat
state, stale run token or cross-owner reuse. Otherwise keep the run-scoped process.

Keep a stable public instruction/tool prefix before per-request context. The
[CLI's own caching](https://code.claude.com/docs/en/env-vars) is not a Max-controlled cache API;
prove hits and latency on the pinned version, do not persist a new screen/history cache.
Compare time to first fully validated proposal and to verified end result, not tokens
per second. Test smaller models only for bounded single-step follow-ups; show measured
results and get consent before a model is chosen, never switch on an error.

One authenticated, revocable consent per provider, resolved model, verified destination and
disclosure revision. Explain that Max sends the necessary request and “the accessible text
of that window, which can include text you can't see.” Check before queue claim, transfer
and input. Changed binding requires fresh consent. No separate Fast activation/device proof
or biometric prompt for this disclosure. Task 717 owns the action-card biometric change;
other proofs and authenticated ownership stay. Provider consent is not action approval.

Fence and taint the minimum bounded text before sending; no credential, secure-field,
unrelated window/history, attachment or Live content. Do not log bodies, headers or raw
provider errors. An image needs separate review and explicit consent; no transfer is
authorized by this doc. A streaming API with an independently reviewed, separately configured
endpoint and Mac Keychain key is optional later, never a subscription credential reuse.
Missing eligibility fails with a reason, not a fallback. Go keeps its existing public,
read-only registry and whole-batch checks; no desktop registration here.
