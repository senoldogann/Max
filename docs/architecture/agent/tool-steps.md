# Max architecture: agent and approvals: tool steps

Part of [Max architecture: agent and approvals](../agent.md).

- **Tool steps (task 548):** every tool call a run makes is persisted as a `tool_step` run event: a closed
  `kind` (no catch-all; a tool with no kind fails the unit test that walks the registry), the tool, a target
  only where an allowlisted extractor can name one without content (a site's host with port and userinfo
  stripped and punycoded, never an IP literal or a local-network name; an app's name; a file's name without
  its folder), a closed outcome and reason, counts the arguments carry, and timing. Typed values, queries
  and page text never enter a step; `browser_act`, `desktop_act` and memory queries name no target. Cards
  (the secret card included) and a question are part of the answer and record no step. An approval wait is its own `approval_ask`
  step with the decision as its outcome, recorded before the call it gated. `web_search` records its step
  like any other tool, never its query. A sub-agent start never reaches the MCP server, so its step is
  built from the stream's tool call with outcome `unknown` and no duration (see [Sub-agents](sub-agents.md)). Steps ride the run-event stream like every other event: an older app skips the unknown
  type, and `kind`, `outcome` and `reason` are listed in `open-response-fields.json` with MaxKit decode
  proofs, so their sets can grow once a `stable-*` tag carries the list. API stays 3.

- **Writing steps (task 752):** dispatch steps and refusal events write off the event loop in registration
  order. A finished refusal and its step register together. The run drains registered writes before the
  terminal event, including on Stop. Approval-wait steps and provider sub-agent starts keep their own paths.
  Teardown fences decisions, drains dispatch, and expires approvals off-loop before terminal (task 846).

- **Rollback (task 885):** an update without migrations can leave newer events in SQLite.
  Writers keep the closed vocabulary. A reader with this adapter maps a future `tool_step`
  error code to `other`, an outcome to `unknown`, and a reason to no known reason. Future
  tokens are lower snake case, beginning with a letter, at most 64 ASCII characters.
  Originals stay in the log and in typed replay metadata; neither the stream nor the steps
  sheet exposes them. Future step kinds and refusal reasons or categories use a generic
  display token, never a guessed action, permission, resolution or terminal state.
  This protects rollbacks **to builds containing the adapter**, not older installed engines.
