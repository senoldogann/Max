# Max Avatar Motion & State Logic

This document defines where Max's visual identity assets live and how the apps (`MaxKit` on iOS 26 / macOS 26) map `maxd` runtime events to the 15 animated avatar states.

Asset registry: `assets/brand/manifest.json`  
Design tokens & placement: `docs/design.md`  
Engine events & subsystems: `docs/architecture.md`

## 1. Where each asset is used

| Surface | Asset | Notes |
|---|---|---|
| iOS 26 top-center avatar (80 pt by default) | `animations/<state>/<state>-alpha.mov` | Transparent, never clipped; see "Framing" below. The name pill sits under the elf's feet. |
| Profile sheet avatar | `animations/<state>/<state>-alpha.mov` | Reflects live `maxd` state in real time. |
| macOS 26 sidebar header | `animations/<state>/<state>-alpha.mov` | Same state reducer as iOS via `MaxKit`. |
| App Icon (iOS & macOS) | `avatar/max-avatar-1024.png` | The elf on a flat pale cobalt (`#E8EEF9`) square; the Mac set puts the same art in the 824 px rounded square of the macOS icon grid. Never animate the app icon. |
| Marketing / docs / high-res static fallback | `avatar/max-avatar-master.png` | 2048 px transparent cutout of the elf. The apps never decode it. |
| In-app still (before a clip's first frame, Reduce Motion, background) | `avatar/max-avatar-still.png` | The cutout placed in the clips' 720 px transparent frame, at the resting elf's exact size and place, so the still never pops in at another size. |
| macOS menu bar item | Outline status glyph + accent dot | Do not run video in the 22 pt menu bar; map state accent token (`statusGreen`, `statusBlue`, `statusAmber`, `destructive`) to the status dot. |

## 2. The 15 avatar states

Every state clip is `720×720` (`1:1`), 24 fps, 8 s, silent, HEVC with a premultiplied alpha channel
in a `.mov`, and starts and ends on the resting elf (the still) for clean transitions. Outside the
elf and its effects every pixel is transparent: there is no backdrop, so the clips sit on the light
and the dark background alike.

### Framing

The resting elf fills `x 224–495, y 259–557` of the 720 px frame; the rest is room for jumps,
rings and sparkles (the `completed` hop rises to `y ≈ 150`, the `voice_live` rings reach the frame
edge). No clip touches the frame's edge in any frame: `voice_live`, `writing` and `completed` fade to
transparent over their outer 40 px, so a ring, stroke or sparkle never ends in a straight cut.
`AvatarFraming.clipFrame(size:elfShare:)` scales the frame so the resting elf is 80 % of the
avatar's size (60 % inside an Appearance disc) and centers it in the avatar's square. The avatar
takes only that square in layout and draws the larger clip frame over its surroundings without
clipping it, so a jump is never cut. The disc, when chosen, is drawn behind the transparent clip,
with a `1 pt` `separator` ring in Dark Mode; without a disc nothing is drawn behind the elf.

### Continuous loops (`loop: true`)

| State | Visual cue | When to show |
|---|---|---|
| `idle` | Gentle breathing sway, natural blink | Connected to `maxd`, no active run, no pending approval. |
| `thinking` | Tilts its head side to side and taps its cheek; three cobalt pearls orbit its hood | Model turn active (reasoning/planning) with no specific tool running yet. |
| `searching` | Peers through a small silver magnifying glass sweeping left and right | Web search, reading docs/pages, grepping files, or gathering context without mutating state. |
| `browser_use` | Taps a floating frosted-glass card whose blue lines scroll up | Active Playwright / Chrome navigation or `browser_act` interaction. |
| `desktop_act` | Two tiny bounces; each paw tap sends a soft blue ripple | Active macOS Accessibility / `desktop_act` / CGEvent / Vision OCR step. |
| `writing` | Writes glowing cobalt strokes in the air with a tiny silver quill | Drafting messages, emails, code, notes, or streaming a long written response. |
| `creating` | Three cobalt cubes click together above its paws, then dissolve | Generating artifacts, files, structured plans, images, or scaffolding new work. |
| `voice_live` | Talks happily while thin light-blue sound rings ripple out | Active push-to-talk dictation (`DictationTranscriber`) or streaming spoken reply (`AVSpeechSynthesizer`). |
| `ask_risky` | Leans forward with a paw raised; a warm amber glow (`badgeYellow`) pulses along its hood | Run paused at the approval gate waiting for owner confirmation. |
| `schedule_run` | A luminous cobalt clock ring orbits it while it nods along | Background recurring or one-off scheduled task running autonomously. |
| `sleeping` | Dozes with closed eyes, a small bubble drifting up | `maxd` unreachable (iOS offline/cached mode), Mac display asleep/locked while idle, or explicit quiet/sleep mode. |

### One-shot reactions (`loop: false`)

Play once from start to finish, then transition cleanly back to the current underlying state (usually `idle`, or `thinking` if the run continues).

| State | Visual cue | When to show |
|---|---|---|
| `memory_saving` | Hugs a glowing cobalt orb that sinks into it with a soft blue flash | The agent calls `memory_write` (SOUL.md), `memory_edit` (MEMORY.md) or `memory_append`. |
| `completed` | One happy hop straight up with green sparkles (`statusGreen`) | Ordinary interactive or scheduled run finishes cleanly. |
| `goal_achieved` | Jumps with both paws raised in a burst of gold and cobalt sparkles | A goal the app already listed moves to `done`: the owner's mark in the goal menu, or any earlier list reload that shows the move. One-shot, then back to the run's state. |
| `blocked` | Flinches, one quick head shake, a coral-red glow (`destructive`) along its hood | Run fails or blocks (locked screen, expired Screen Recording grant, provider quota exhausted, network failure). |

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
   - `memory_write`, `memory_edit`, `memory_append` (as `engine/src/maxd/agent/tools/memory.py` registers them) → `memory_saving` (one-shot: the tool call also queues the reaction)
   - `write_file`, `create_*`, `generate_*` → `creating`
   - `send_message`, `draft_*`, `edit_file`, or streaming assistant text delta (> 40 chars) → `writing`
6. **Active run without a specific tool:**
   - If the run was triggered by a schedule and no interactive chat run is active → `schedule_run`.
   - Otherwise (model turn in progress) → `thinking`.
7. **Fallback:** `idle`.

## 4. Anti-flicker & playback rules

- **Minimum dwell time (`1.2 s`):** When switching between continuous tool states (e.g. `searching` → `thinking` → `browser_use`), hold the current clip for at least `1.2 s` unless preempted by a higher-priority state (`ask_risky`, `voice_live`, `blocked`, `goal_achieved`, `completed`). This prevents rapid tool loops from causing visual jitter.
- **Crossfade (`200 ms`):** Crossfade opacity over `0.2 s` (`easeInOut`) between clips. The still shows only until a clip has its first frame on screen (`AVPlayerLayer.isReadyForDisplay`), then goes: the clips are transparent, so a still left underneath would show through a jump. Once any clip is on screen the still stays away across later crossfades.
- **Transparent playback:** The `AVPlayerLayer` asks for BGRA pixel buffers (`pixelBufferAttributes`) so the alpha channel survives decoding, uses `.resizeAspect` so the whole frame shows, and has no background of its own, on iOS and macOS alike.
- **Audio session safety:** The clips have no audio track, and the player still sets `isMuted = true` and `preventsDisplaySleepDuringVideoPlayback = false` so background music, podcasts, and voice dictation are never interrupted.
- **Power efficiency:** Pause playback automatically when the app enters the background (`scenePhase != .active`) or when `accessibilityReduceMotion` is enabled (fall back to `max-avatar-still.png` + subtle color dot from `docs/design.md`).

## 5. Adding or swapping clips later

`MaxKit` mirrors the 15 enum cases of `assets/brand/manifest.json` rather than hardcoding raw filenames. Replacing an animation means dropping a new `720×720` silent HEVC-with-alpha clip at `assets/brand/animations/<state>/<state>-alpha.mov`, framed like the others (resting elf at the bounds in "Framing") and starting and ending on the resting elf. Check it on a dark background before shipping: a matte that keeps a floor shadow or turns a glow grey shows up there first. `voice_live` and `memory_saving` were re-keyed from their opaque renders this way: Apple Vision's subject mask for the elf and a blue-difference key against a fitted backdrop for the rings and the orb's glow.
