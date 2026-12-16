# Max architecture: engine and API: project

Part of [Max architecture: engine and API](../engine-api.md).

## Repository layout

```text
engine/            uv project "maxd" (Python 3.13)
  src/maxd/<subsystem>/   one directory per box in the diagram
  src/maxd/defaults/      IDENTITY.md, SOUL.md and MEMORY.md templates included in the wheel
  tests/unit/             pure functions
  tests/integration/      real Chrome, real API calls; `mac` marker for macOS-only tests
  tests/support/          shared test doubles, imported as `support.<module>`
  bench/                  speed budgets, run on the owner's Mac
apps/project.yml   one XcodeGen project: iOS app, Mac app, embedded MaxAgent
apps/MaxKit/       Swift package shared by both apps
apps/ios/, apps/mac/, apps/agent/   target sources (agent = the C launcher)
docs/              architecture.md, architecture/, design.md, design/, research/
```

## Porting from Dot

Ported (adapted, split into files under 400 lines): browser snapshot pipeline (`snapshot.py`, 778), the parts of
`driver.py` and `session.py` that launch, act, settle and screencast, cookie import (`chrome_import.py`, 355;
not wired, see Browser), payment guard (`payment_guard.py`, 358), desktop accessibility, views, input, screen
state and live (`ax.py`, `views.py`, `input.py`, `screen.py`, `live.py`; the skeleton, diff and search views are
not wired, see Desktop), the Claude Code stream adapter (the
core of `claude_code/run.py`), APNs (`notify/apns.py`). Expected total about 9,000 lines before splitting.
Left behind: roadmap and item machinery, the web UI, Tauri, other providers and
runtimes, campaign and bot systems, custom merge and test tooling.

## Build order

1. **Skeleton:** engine with store, API, one provider and resumable SSE; Mac app chat screen streaming a reply.
2. **Browser:** Max Chrome profile, cookie import, browser engine port, browser live view.
3. **Desktop:** MaxAgent packaging and grants onboarding; desktop engine port; desktop live view.
4. **iPhone:** pairing over Tailscale, chat, approvals, live view, APNs.
5. **Life:** goals, schedules, SOUL.md and MEMORY.md, activity, voice.

Each step ends with the owner using it on the Mac before the next starts.
