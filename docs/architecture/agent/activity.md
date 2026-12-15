# Max architecture: agent and approvals: activity runs

Part of [Max architecture: agent and approvals](../agent.md).

- **Activity runs (task 539):** the activity tab lists one row per run, not chats. When a run ends, its
  title (the prompt's first line), one-line outcome and narrative (from the model's reply, or the error)
  are stored on the run row (migration 30) and served as optional `outcome`/`narrative` on
  `GET /v1/activity`; they are never recomputed on read. `GET /v1/runs/{id}/steps`, behind the
  `activity_run_steps` feature, returns the run's `tool_step` events grouped by their `agent`: MAIN (0),
  then each sub-agent the CLI started (1, 2, ... by start order). The steps are the ones task 547 records
  and nothing more: a start is the `subagent_start` step under the agent that started it, and a
  sub-agent's own calls are its MCP calls' steps, stamped with its number through the call id, so they
  carry a target and outcome like the main agent's. The start's `subagent` tool call drops its input once
  the parser has read `subagent_type`, so the sub-agent's instructions never ride in a run event. API
  stays 3; the new feature value and step fields need a `stable-*` tag before the engine sends them to
  shipped apps.
