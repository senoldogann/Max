# Max architecture: agent and approvals: approval gate

Part of [Max architecture: agent and approvals](../agent.md).

- **Approval gate:** two modes per conversation and per schedule, under the owner's
  permission policy (see [Permissions](../../permissions.md)). The gate reads the policy on
  every check: an explicit Ask or Block applies in every mode, Full Auto included,
  while Inherit follows the mode. The one exception to every "asks in every mode" rule on this page
  and in the docs it links is [Never ask](../../never-ask.md) (task 830, the owner's decision): while it
  is on, every ask (policy Ask, Ask Risky, taint asks, the always-ask paths, schedule asks) runs as Allow
  with no card, and pending cards resolve as allowed. Block still refuses, the hard refusals stay, and the
  same action the owner denied earlier in a run, under an unchanged policy, still refuses when checked
  again after Never ask is turned on. Block refuses without asking; Ask pauses for a
  decision. Each check, and the per-step `live` re-check inside a multi-step act,
  reads the policy and the run state in one statement on one connection, off the
  event loop, so a locked database waits in a thread instead of holding the loop.
  `ask_risky` pauses on paying, sending messages or mail, deleting and changing system settings, and asks on the Mac
  or by an actionable push on the phone. The gate classifies the resolved target (element name and role, URL, form
  fields), not the bare call, using Dot's payment guard as the starting point. A browser button
  no label pattern reads is judged deterministically by its form (`gate/judge.py`): icon-only in a
  content form sends, in a search form it searches, and an unreadable label in a content form — or
  an icon with no recognisable form — is unknown and asks instead of allowing. A known
  non-sending label stays harmless in a form, including one that only opens a file chooser or
  stages a file ("Attachment", "Dosya ekle"), because the upload itself has its own gate; a
  label that also carries a commit word ("Upload and send") still asks. A model judge
  would sit behind that same function, consulted only on unknown; it is not built because a
  provider call per click breaks the 200 ms p50 gated-call budget, and if it ever is, its failure
  must keep the unknown verdict, never fall back to allowing. The agent's `schedule_create` and
  `schedule_delete` ask on a card in every mode, except while Never ask is on ([never-ask.md](../../never-ask.md)) (task 326; see [Schedules](../schedules.md)): a schedule
  runs the agent unattended later, and until conversation taint (task 319) and the `run_commands`
  category (task 320) land every chat counts as tainted. Create sits under System settings and delete
  under Delete, so a Block on either refuses without a card; `schedule_list` never asks.
  Regardless of mode: web page text
  and desktop views enter the prompt tagged as untrusted data, and Max never types into password fields or
  operates system security prompts (macOS blocks most of that anyway).
  Max fixes the run ID, approval mode and schedule ID when execution starts.
  For tool-capable runs the transaction that first writes Running also snapshots the category
  choices, policy revision, stored Never Ask flag, and modes of the run, its chat and any schedule
  (task 386). Capturing the flag does not change call-time approval behavior. A queued message
  gets its snapshot only on claim. A returned claim discards it. A later row read cannot replace
  it, and without it no tool lease opens. Recovery interrupts active runs; a resume starts a new
  run. This in-memory snapshot grants nothing. Comparing it to current policy on each step is
  **planned**; per-site rules and scoped grants still use the existing gate.
  Each local Claude process receives
  its own temporary MCP token in its environment; Max keeps only the token's hash and revokes it before
  recording the terminal event, including when a run fails or is cancelled. Tool handlers receive the verified
  context from the HTTP request. Interactive runs freeze the conversation's mode when they start; risky actions
  in `ask_risky` wait up to ten minutes for one paired-device decision. Denying or timing out prevents other
  risky attempts in that run. Approval summaries quote the resolved target and leave typed contents out.
  Pending approvals expire when the run stops or on engine recovery. A scheduled `ask_risky` run asks the same
  way: it stays in flight, its activity row reads "Waiting for your approval" with the schedule's name and
  carries the approval's id, so the apps open the Approvals panel on that approval from the row, and it
  continues or fails once the owner decides. When the approval resolves, the same row becomes the run's
  finish row and drops the id. The row's `detail` keeps the English sentence for older clients. `state`
  says what the row is: `waiting` while the approval is pending, `running` while the run is still in
  flight, then `finished`, `failed` or `interrupted` once the run ends. Running rows come only with
  `include_running=true`, because an app that predates the state fails to decode the whole feed on one;
  without it the feed lists finished runs and waiting scheduled runs as before. A running row covers
  every queued or running run, chat or scheduled; its `detail` names the tools the run has used so far,
  its `actions` stay empty until it uses one, and a chat run waiting on an approval carries its id.
  `approval_summary` carries the raw approval summary without the prefix, so the apps format their own
  localized "Waiting for your approval: …" around it; the other rows carry no summary; `detail` retains
  tool names or legacy English error text for older clients.
  The apps localize known run codes in Activity, Feed, streamed replies and stored history; only an
  unknown code displays the engine's diagnostic. Optional `error_detail` supplies stable context for
  owner stop, daemon restart, schedule-provider mismatch and desktop readiness; a `quota` error
  carries `resets_at`, the epoch second its usage window resets, so the apps word the reset time
  in the owner's language and time zone instead of parsing the English message. Engine-owned Activity
  titles use an optional `engine_title_kind` so older apps can still read the original `title_kind`. `title_kind` says what a row's `title` is: the run's prompt, or
  one of the engine's own fallbacks (`scheduled` and `chat` when no prompt is left, `restarted` when a
  restart cut the run short, `memory_tidy` for the memory tidy run). The apps format the fallbacks from
  their catalog and show a prompt title as it arrived; `title` keeps the English text for older clients.
  A row without its `title_kind` still fails to decode; a `title_kind` the
  apps do not know reads as unknown and shows the row's title as it arrived
  (see [Versions](../engine-api/versions.md)).
