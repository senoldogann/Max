# Max Avatar Motion & State Logic

This document defines where Max's visual identity assets live and how the apps (`MaxKit` on iOS 26 / macOS 26) map `maxd` runtime events to the 15 animated avatar states.

Asset registry: `assets/brand/manifest.json`  
Design tokens & placement: `docs/design.md`  
Engine events & subsystems: `docs/architecture.md`

## 1. Where each asset is used

| Surface | Asset | Notes |
|---|---|---|
| iOS 26 top-center avatar (80 pt circle) | `animations/<state>/<state>-square.mp4` | Clipped to `Circle()`, `namePill` overlaps bottom by 12 pt. |
| Profile sheet avatar | `animations/<state>/<state>-square.mp4` | Reflects live `maxd` state in real time. |
| macOS 26 sidebar / inspector header | `animations/<state>/<state>-square.mp4` | Same state reducer as iOS via `MaxKit`. |
| App Icon (iOS & macOS) | `avatar/max-avatar-1024.png` | Static 1024×1024 master; never animate the app icon. |
| Marketing / docs / high-res static fallback | `avatar/max-avatar-master.jpg` | 2K original Pebble keyframe. |
| In-app still (under the video, Reduce Motion, background) | `avatar/max-avatar-still-384.jpg` | The idle clip's first frame at 384 px, framed like every clip so the still never pops in at another size; enough for the largest (112 pt) avatar at 3x. The apps never decode the 2K master. |
| macOS menu bar item | Outline status glyph + accent dot | Do not run video in the 22 pt menu bar; map state accent token (`statusGreen`, `statusBlue`, `badgeYellow`, `destructive`) to the status dot. |

## 2. The 15 avatar states

Every state clip is `720×720` (`1:1`), silent (`-an`, no audio track), H.264 `yuv420p` with `+faststart`, and starts/ends on the exact same neutral Pebble keyframe for clean transitions.

### Continuous loops (`loop: true`)

| State | Visual cue | When to show |
|---|---|---|
| `idle` | Calm breathing float, natural blink | Connected to `maxd`, no active run, no pending approval. |
| `thinking` | Upward curious tilt, blue pulse, orbiting silver pearls | Model turn active (reasoning/planning) with no specific tool running yet. |
| `searching` | Frosted-glass magnifying lens gliding over visor | Web search, reading docs/pages, grepping files, or gathering context without mutating state. |
| `browser_use` | Horizontal sapphire scan beam across visor | Active Playwright / Chrome navigation or `browser_act` interaction. |
| `desktop_act` | Crisp micro-bounces + orbiting silver click ripples | Active macOS Accessibility / `desktop_act` / CGEvent step. |
| `writing` | Floating brushed-silver stylus tracing cobalt strokes | Drafting messages, emails, code, notes, or streaming a long written response. |
| `creating` | Translucent cobalt-silver 3D cubes assembling above head | Generating artifacts, files, structured plans, images, or scaffolding new work. |
| `voice_live` | Eyes morph into audio bars + expanding acoustic rings | Active push-to-talk dictation (`DictationTranscriber`) or streaming spoken reply (`AVSpeechSynthesizer`). |
| `ask_risky` | Polite forward lean + pulsing warm amber halo (`badgeYellow`) | Run paused at the approval gate waiting for owner confirmation. |
| `schedule_run` | Luminous silver-cobalt circular orbit arc | Background recurring or one-off scheduled task running autonomously. |
| `sleeping` | Dimmed closed resting eyes + gentle drifting bubbles | `maxd` unreachable (iOS offline/cached mode), Mac display asleep/locked while idle, or explicit quiet/sleep mode. |

### One-shot reactions (`loop: false`)

Play once from start to finish, then transition cleanly back to the current underlying state (usually `idle`, or `thinking` if the run continues).

| State | Visual cue | When to show |
|---|---|---|
| `memory_saving` | Luminous cobalt-silver orb absorbing into visor | Agent invokes a `SOUL.md` or `MEMORY.md` update tool. |
| `completed` | Joyful elastic hop + emerald glow (`statusGreen`) | Ordinary interactive or scheduled run finishes cleanly. |
| `goal_achieved` | Triumphant rise + hovering gold/cobalt miniature crown | A Goal transitions to status `done` or a major milestone finishes. No event the apps receive says a goal was reached, so the apps never play it. |
| `blocked` | Brief damped horizontal shake + coral-red rim (`destructive`) | Run fails or blocks (locked screen, expired Screen Recording grant, provider quota exhausted, network failure). |

## 3. Priority & resolution rules (pure reducer)

Multiple signals can be true at once (for example, a scheduled run hits the approval gate, or dictation starts while idle). `MaxKit` resolves the displayed state via a pure function `resolveAvatarState(snapshot) -> AvatarState` using strict precedence from highest to lowest:

1. **Connection / availability:** If `maxd` is unreachable (iOS offline) → `sleeping`.
2. **Active voice session:** If owner is dictating or Max is speaking a reply → `voice_live`.
3. **Human-in-the-loop gate:** If any active run is paused on `ask_risky` → `ask_risky` (always preempts `browser_use`, `desktop_act`, `schedule_run`, etc.).
4. **One-shot reaction queue:** If a non-expired one-shot event just fired:
   - `blocked` > `goal_achieved` > `memory_saving` > `completed`.
5. **Active tool execution (during a run):** Map the currently executing tool name/category:
   - `desktop_*` → `desktop_act`
   - `browser_act`, `browser_navigate`, `browser_click` → `browser_use`
   - `web_search`, `browser_read`, `read_file`, `grep`, `find` → `searching`
   - `memory_write`, `memory_append` → `memory_saving` (one-shot: the tool call also queues the reaction)
   - `write_file`, `create_*`, `generate_*` → `creating`
   - `send_message`, `draft_*`, `edit_file`, or streaming assistant text delta (> 40 chars) → `writing`
6. **Active run without a specific tool:**
   - If the run was triggered by a schedule and no interactive chat run is active → `schedule_run`.
   - Otherwise (model turn in progress) → `thinking`.
7. **Fallback:** `idle`.

## 4. Anti-flicker & playback rules

- **Minimum dwell time (`1.2 s`):** When switching between continuous tool states (e.g. `searching` → `thinking` → `browser_use`), hold the current clip for at least `1.2 s` unless preempted by a higher-priority state (`ask_risky`, `voice_live`, `blocked`, `goal_achieved`, `completed`). This prevents rapid tool loops from causing visual jitter.
- **Crossfade (`200 ms`):** Preload the next `AVPlayerItem` and crossfade opacity over `0.2 s` (`easeInOut`) while keeping the static `max-avatar-still-384.jpg` underneath so a frame never flashes blank.
- **Audio session safety:** All `*-square.mp4` clips have no audio track, and the player should still set `isMuted = true` and `preventsDisplaySleepDuringVideoPlayback = false` so background music, podcasts, and voice dictation are never interrupted.
- **Power efficiency:** Pause playback automatically when the app enters the background (`scenePhase != .active`) or when `accessibilityReduceMotion` is enabled (fall back to `max-avatar-still-384.jpg` + subtle color dot from `docs/design.md`).
- **Dark mode framing:** Clips have a `#FAFAFA` studio backdrop. In Dark Mode (`#000000`), render the 80 pt circle with a subtle `1 pt` `separator` (`#2C2C2E`) ring so Pebble reads like a crisp luminous portrait badge.

## 5. Adding or swapping clips later

`MaxKit` should read `assets/brand/manifest.json` (or mirror its 15 enum cases) rather than hardcoding raw filenames. Replacing any animation only requires dropping a new `720×720` silent H.264 clip at `assets/brand/animations/<state>/<state>-square.mp4` with the same neutral Pebble start/end frame.
