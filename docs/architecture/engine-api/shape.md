# Max architecture: engine and API: shape

Part of [Max architecture: engine and API](../engine-api.md).

## Shape

```text
iPhone: Max (SwiftUI, iOS 26)                 Mac: Max.app (SwiftUI, macOS 26)
   │ HTTPS via tailscale serve, APNs pushes        │ loopback HTTP      └─ Contents/Library/LoginItems/MaxAgent.app
   └───────────────────────┬────────────────────────┘                       (the launcher, LaunchAgent via
                           ▼                                                  SMAppService, holds the privacy grants)
                 maxd (Python 3.13 daemon, 127.0.0.1:8770; child of MaxAgent)
                   ├─ api        REST, resumable SSE, one binary WebSocket for live view
                   ├─ agent      runs, tool registry, approval gate
                   ├─ providers  claude-subscription (CLI), opencode-go (chat and public web reads); claude-api planned
                   ├─ browser    Playwright + CDP on Max's own Chrome profile
                   ├─ desktop    Accessibility and CGEvent input (PyObjC)
                   ├─ live       CDP screencast frames, ScreenCaptureKit → VideoToolbox H.264
                   ├─ schedules  goals, recurring and one-off tasks
                   ├─ memory     SOUL.md, MEMORY.md
                   ├─ notify     APNs straight from the Mac
                   └─ store      one SQLite file
```

Two languages, each where it is strongest: Swift for the apps and the launcher, Python for the engine.

## Why this shape

- **The engine is Python because the fast parts already exist.** The owner's previous project (Dot) delivered the
  speed the owner wants: ref-based accessibility snapshots with diffs, multi-step act calls that return the settled
  result, 60 to 120 ms settle waits, Playwright's AI aria snapshot pruned by pure functions, CDP screencast, and
  ScreenCaptureKit + VideoToolbox live view at 57 fps, 15 ms encode per frame and 1 to 1.5 Mbit/s. Max ports those
  pieces into small files (see "[Porting from Dot](project.md#porting-from-dot)") and leaves the rest of Dot behind.
- **Playwright has first-class Python clients, not Swift ones.** A Swift CDP driver costs months for no speed gain;
  the bottleneck is page load and the model, not the driver language.
- **TCC is solved by the launcher.** macOS attributes the grants of a child process to the app that spawned it,
  so MaxAgent starts maxd with `posix_spawn` and waits, as Dot's 72-line launcher does. A dev `uv run maxd`
  gets the grants of the terminal that starts it.
- **Native SwiftUI** because the owner's design reference is an iOS app and both platforms are Apple only.
- **Rejected:** a TypeScript daemon (rewrites the proven engine); an all-Swift engine (no Playwright); a Swift helper
  per capability (an IPC hop on every action; revisit only for a TCC problem the launcher cannot solve);
  Electron or Tauri (not native).
