# Max architecture: apps: packaging

Part of [Max architecture: apps](../apps.md).

## Mac packaging and permissions

The launcher is in `apps/agent/` (`max_agent.c`, its Info.plist, entitlements and LaunchAgent plist), and the
Mac app registers it in `apps/mac/AgentRegistration.swift`.

- **One app.** Max.app embeds MaxAgent.app at `Contents/Library/LoginItems/` and its LaunchAgent plist at
  `Contents/Library/LaunchAgents/` (with `BundleProgram`), registered with `SMAppService.agent(plistName:)`. One
  install, one version, shown properly in Login Items; approval state is readable in code.
- **Open at login.** Max.app also registers itself with `SMAppService.mainApp` (`apps/mac/LoginItemRegistration.swift`),
  which brings the app, its menu bar item and the approval and pairing notices back after a restart; Login Items
  lists it as a second "Max" entry next to MaxAgent. The first launch registers it (on by default); the
  `loginItemRegistrationAttempted` flag is written once the item reads on, including when it was already on, so
  turning it off later is never undone. A failed first attempt leaves the flag unset, shows the error in Setup, and
  is retried at the next launch. The Setup switch (`.maxSwitch`) always shows what macOS reports.
- **MaxAgent** is the C launcher ported from Dot (`dot_app.c`), signed with the owner's Developer ID under a fixed
  bundle id, hardened runtime, secure timestamp. Grants stick to bundle id + team id, so updates keep them. It never
  disclaims responsibility, never starts maxd through `open`, never double-forks. Its Info.plist carries every usage
  string maxd can trigger, and it has the Apple Events entitlement.
  Forwarded signals wait until the child has been assigned at startup. At exit, the launcher observes the child
  without reaping it, disarms forwarding, then releases the PID. `bash apps/scripts/test-launcher-signals.sh`
  checks the ordering with an instrumented fixture and two real startup signal cases. The latter builds a
  throwaway launcher whose account lookup can only return a temporary home. It verifies the lookup substitution
  in the binary before starting a tiny fake engine. Neither check starts the packaged launcher or engine.
