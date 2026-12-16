# Max architecture: apps: grants

Part of [Max architecture: apps](../apps.md).

## Mac packaging and permissions

- **Grants:** Accessibility, Screen Recording, Automation per scripted app, Full Disk Access to read
  Messages (task 611), and Calendar and Reminders (task 440). MaxAgent carries the
  `com.apple.security.personal-information.calendars` entitlement: under the hardened
  runtime macOS shows no EventKit prompt without it, for Reminders as well as Calendar. Input Monitoring only if an event tap is
  added. Onboarding in Max.app reads grant status from a maxd endpoint, because maxd (through MaxAgent) is the
  process that holds them. Mac Settings → Permissions reads the device-authenticated `GET /v1/permissions`
  endpoint and links to the matching System Settings pane. Refresh uses preflight checks only, without prompts;
  the one prompt is setup's Calendar/Reminders “Allow…” row, through the Mac-only
  `POST /v1/permissions/request`.
  Messages is the one scripted Apple Events target (to send an iMessage): its Automation row is read with
  `AEDeterminePermissionToAutomateTarget` without asking, and left out while Messages is not running, because
  macOS cannot answer for a closed app. `full_disk_access` is probed by opening `chat.db` (or the TCC database
  when Messages was never set up) read-only; macOS never prompts for it. Settings → Permissions on both the
  Mac and the iPhone shows a Full Disk Access row; the iPhone still leaves the Automation rows out. Mac Settings → Claude reads
  and saves the Claude model and effort through the Mac listener's `GET /v1/settings` and `PUT /v1/settings/claude`; a save stops
  maxd so it starts again with the values, and the pane says so. The Claude model choice is the one phone-writable Claude setting:
  the device-authenticated `GET` and `PUT /v1/settings/claude-choice` accept only `claude_model` and `claude_effort` and refuse
  every other field, because the phone needs to switch the model away from the Mac while the settings file also holds APNs
  credentials and Mac-only configuration. The Mac settings routes stay local to the Mac listener; the phone route never reads or
  writes `provider`, the APNs keys, `public_url`, `tailnet_port`, `opencode_go_model` or `instant_commands`.
- **Development loop:** restart with `launchctl kickstart -k`, never `uv run maxd` from a terminal, which would
  attach the grants to the terminal.
- **macOS asks to re-confirm Screen Recording about monthly.** maxd detects it, fails desktop runs with that reason
  and pushes it to the phone.
- **Emergency stop (task 694):** Press Esc twice within one second while Max is sending input or showing its
  pointer. Only those runs stop. Authenticated `GET /v1/permissions` reports `esc_stop`; the engine only
  checks permission, never prompts. The apps show it as the "Esc to stop" row (task 695):
  Mac onboarding and Settings → Permissions, and read-only on the iPhone. Its button opens
  System Settings → Privacy & Security → Input Monitoring, where the owner allows MaxAgent;
  the app never calls `CGRequestListenEventAccess()`, which would name the app instead of
  MaxAgent, and there is no fallback.
  Input Monitoring must be granted to MaxAgent, and Secure Event Input
  (password entry or Terminal's secure keyboard entry) blinds the tap. It never consumes or stores keys.
