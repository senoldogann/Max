# Max architecture: agent and approvals

One file per area; a feature changes only its own file.

## Parts

- [Runs and the loop](agent/runs.md): the provider loop and Max's tools.
- [Tool steps](agent/tool-steps.md): the `tool_step` run event.
- [Sub-agents](agent/sub-agents.md): `max-worker` sub-agents.
- [Activity runs](agent/activity.md): one activity row per run.
- [Deferred tool definitions](agent/deferred-tools.md): deferred MCP tool definitions.
- [Owner steering](agent/steering.md): messages sent while a run works.
- [`web_fetch`](agent/web-fetch.md): the read-only fetch tool.
- [Apple Mail](agent/mail.md): read mail and save drafts, never send.
- [Messages](agent/messages.md): the iMessage tools.
- [`watch_video`](agent/watch-video.md): video captions.
- [`generate_image`](agent/generate-image.md): drawn pictures.
- [Owner screenshot](agent/owner-screenshot.md): capture and publication boundaries (planned).
- [History across turns](agent/history.md): tool results across turns.
- [Approval gate](agent/approval-gate.md): modes, categories and the gate.
- [Never ask](../never-ask.md): the owner's switch that turns every ask into Allow (task 830).
- [Progress watchdog](agent/watchdog.md): loops, cycles and silent runs.
- [Vault](agent/vault.md): the signed Keychain helper.
- [Notifications](agent/notifications.md): APNs pushes.
- [Working through a failure](agent/failure.md): safe assumptions and recovery routes.
