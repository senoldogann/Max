# Max Brand Assets (`plush-elf`)

Static avatar, App Icon master, and 15 state-driven motion clips for Max (`docs/design.md`): a plush
elf in a cobalt hood, approved by the owner on 2026-12-11.
See [`docs/avatar-motion.md`](../../docs/avatar-motion.md) for the complete state-machine precedence, tool-to-state mapping, framing and SwiftUI playback rules. Machine-readable registry lives in `manifest.json`, with the source render of every clip.

## Directory layout

```text
assets/brand/
├── manifest.json                 # Machine-readable registry (15 states)
├── avatar/
│   ├── max-avatar-master.png     # 2048x2048 transparent cutout of the elf
│   ├── max-avatar-still.png      # 720x720 transparent still, framed exactly like the clips
│   └── max-avatar-1024.png       # 1024x1024 iOS App Icon: the elf on flat pale cobalt
└── animations/
    └── <state>/
        └── <state>-alpha.mov     # 720x720 (1:1), 8 s, silent HEVC with premultiplied alpha
```

The source renders (opaque 1280x720 mp4s, alpha versions, contact sheets) live outside git in the
`elf-mascot-2026-12-10` asset set.

## All 15 states

What each clip shows and when it plays: [`docs/avatar-motion.md`](../../docs/avatar-motion.md).

| State | Clip (1:1, transparent) | Playback |
|---|---|---|
| `idle` | `animations/idle/idle-alpha.mov` | Loop |
| `thinking` | `animations/thinking/thinking-alpha.mov` | Loop |
| `searching` | `animations/searching/searching-alpha.mov` | Loop |
| `browser_use` | `animations/browser_use/browser_use-alpha.mov` | Loop |
| `desktop_act` | `animations/desktop_act/desktop_act-alpha.mov` | Loop |
| `writing` | `animations/writing/writing-alpha.mov` | Loop |
| `creating` | `animations/creating/creating-alpha.mov` | Loop |
| `voice_live` | `animations/voice_live/voice_live-alpha.mov` | Loop |
| `ask_risky` | `animations/ask_risky/ask_risky-alpha.mov` | Loop |
| `schedule_run` | `animations/schedule_run/schedule_run-alpha.mov` | Loop |
| `sleeping` | `animations/sleeping/sleeping-alpha.mov` | Loop |
| `memory_saving` | `animations/memory_saving/memory_saving-alpha.mov` | One-shot |
| `completed` | `animations/completed/completed-alpha.mov` | One-shot |
| `goal_achieved` | `animations/goal_achieved/goal_achieved-alpha.mov` | One-shot |
| `blocked` | `animations/blocked/blocked-alpha.mov` | One-shot |
