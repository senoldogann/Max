# Max Brand Assets (`pebble`)

Static avatar, App Icon master, and 15 state-driven motion clips for Max (`docs/design.md`).
See [`docs/avatar-motion.md`](../../docs/avatar-motion.md) for the complete state-machine precedence, tool-to-state mapping, and SwiftUI playback rules. Machine-readable registry lives in `manifest.json`.

## Directory layout

```text
assets/brand/
├── manifest.json                 # Machine-readable registry (15 states)
├── avatar/
│   ├── max-avatar-master.jpg     # 2K (2048x2048) original Pebble keyframe
│   ├── max-avatar-still-384.jpg  # idle clip's first frame at 384x384, the in-app still under the clips
│   └── max-avatar-1024.png       # 1024x1024 PNG for iOS/macOS AppIcon & Asset Catalog
└── animations/
    └── <state>/
        ├── <state>-square.mp4       # 720x720 (1:1), silent H.264 (+faststart) for circular 80pt avatar
        └── <state>-source-16x9.mp4  # 1280x720 original render (kept outside git)
```

## All 15 states

| State | Primary clip (1:1) | Playback | Visual cue |
|---|---|---|---|
| `idle` | `animations/idle/idle-square.mp4` | Loop | Calm breathing float & blink |
| `thinking` | `animations/thinking/thinking-square.mp4` | Loop | Curious tilt, blue pulse, orbiting pearls |
| `searching` | `animations/searching/searching-square.mp4` | Loop | Frosted magnifying lens scanning visor |
| `browser_use` | `animations/browser_use/browser_use-square.mp4` | Loop | Horizontal sapphire scan beam |
| `desktop_act` | `animations/desktop_act/desktop_act-square.mp4` | Loop | Crisp micro-bounces + orbiting click ripples |
| `writing` | `animations/writing/writing-square.mp4` | Loop | Floating silver stylus tracing cobalt strokes |
| `creating` | `animations/creating/creating-square.mp4` | Loop | Translucent 3D cubes assembling above head |
| `voice_live` | `animations/voice_live/voice_live-square.mp4` | Loop | Audio wave bars + expanding acoustic rings |
| `ask_risky` | `animations/ask_risky/ask_risky-square.mp4` | Loop | Forward lean + pulsing warm amber halo |
| `schedule_run` | `animations/schedule_run/schedule_run-square.mp4` | Loop | Luminous circular clock-orbit arc |
| `sleeping` | `animations/sleeping/sleeping-square.mp4` | Loop | Closed resting eyes + drifting bubbles |
| `memory_saving` | `animations/memory_saving/memory_saving-square.mp4` | One-shot | Cobalt-silver orb absorbing into visor |
| `completed` | `animations/completed/completed-square.mp4` | One-shot | Elastic hop + emerald glow |
| `goal_achieved` | `animations/goal_achieved/goal_achieved-square.mp4` | One-shot | Rising victory + hovering gold/cobalt crown |
| `blocked` | `animations/blocked/blocked-square.mp4` | One-shot | Brief horizontal shake + coral-red rim |
