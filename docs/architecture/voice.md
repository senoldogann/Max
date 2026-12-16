# Voice: talk to Max in a spoken call (planned)

Everything on this page is **planned** (task 618, with task 628 phase 3 and task 458). What exists today:
on-device dictation (`SpeechAnalyzer` with a `DictationTranscriber`, in
`apps/MaxKit/Sources/MaxKit/Dictation/`) and sentence-by-sentence spoken replies (`ReplySpeaker` over
`AVSpeechSynthesizer`, in `apps/MaxKit/Sources/MaxKit/Voice/`). A call is the hands-free loop over those
pieces plus a live speech-to-speech lane; it is not a second assistant.

The design is ported from the owner's earlier project Dot (github.com/senoldogann/Dot, commit `9618eb08`,
`src/dotagent/voice/talk_*.py`) and adapted to Max's rules. Dot's `roadmap/voice-mode-design.md` describes
an older local pipeline and contradicts the shipped Dot code; only its latency measurements are reused
here, not its provider choice.

## Owner decisions this design follows

- Live voice is the owner's own cadence-voice repo: Gemini Live speech-to-speech on a free-tier Gemini
  API key, Turkish first (task 628, owner decision 2026-12-15). Cadence reported first reply audio about
  0.6 s after hand-over and ducking 200–220 ms after the owner starts talking, with cough-proof
  barge-in (task 628 note; re-measured on device in the live-lane slice before it is relied on).
- The voice layer only speaks. Real work starts a normal Max run through `VoiceAgent(work=...)`, so the
  tools, the approval gate and taint do the work exactly as in a typed chat.
- The Gemini key lives in the Keychain (service `Max`) on the Mac, entered through the owner's secret
  setup when the live lane is built, with rotation and erase beside it. It never reaches the phone, the
  repo, a log or the chat transcript. How it travels to Google (header, query or ephemeral token) is
  verified against the cadence-voice source in that slice before any claim is made here.
- On the free tier the microphone audio goes to Google and may be used to improve its products. That is
  stated where the owner turns the lane on, not buried in a settings footnote.

## Two lanes, one call

A call has one screen, one state machine and one transcript. Under it, two lanes can carry the audio:

- **Live lane (default when set up):** cadence-voice/Gemini Live speech-to-speech. The model hears the
  owner, speaks back, and hands work to Max through `work` (below). This is the lane that can act on
  partial speech while the owner is still talking (task 628): reversible preparation starts at once,
  anything the gate would ask about still asks.
- **On-device lane (fallback, and the private choice):** `DictationTranscriber` in, the normal run,
  `ReplySpeaker` out, sentence by sentence as the reply streams. No audio leaves the device; the
  transcript is the only thing the engine sees, as in dictation today. Slower, and it cannot act on
  partial speech, but it works with no key, no network to Google and no free-tier data use.

The lane is chosen before the call starts and shown on the call screen in one place, and announced
aloud when the screen may be locked. It never switches silently mid-call: if the live lane drops, the
call says so and offers the on-device lane or ends. A silent switch would change where the owner's
voice goes without the owner deciding, which the provider rules already refuse for text runs. Enabling
the live lane is a Mac decision; starting a live call from the phone afterwards is allowed, because the
data boundary was already decided, but the lane is still announced before the microphone opens.

## Where it runs

The engine on the Mac hosts the call session, as Dot's daemon did, and cadence-voice runs there: phone
audio relays phone to Mac to Google, and the key never leaves the Mac. The iPhone and the Mac app are
audio endpoints: microphone up, speech down, captions and state on screen. One call at a time, bound to
one chat, on whichever device started it; the other device shows that a call is live and where, cannot
join or hijack it, and can end it through the same authenticated control path. The binding is atomic
(two simultaneous starts, one wins) and leased with a heartbeat, so a crashed call cannot block
readiness forever. Mac sleep ends the call and says so on the phone.

- In the live lane, audio is 16 kHz mono 16-bit PCM up and 24 kHz mono down (Dot's `talk_tally.py`
  rates), framed with hard caps on frame size, frames and bytes per second in both directions, refused
  past the cap rather than buffered, with a drop policy so audio relay cannot stall the engine loop.
  The microphone streams only while the call is open and unmuted; mute stops capture at the endpoint,
  and the pre-roll kept for turn onset is discarded unless a turn actually starts. Bystanders in the
  room are therefore heard by Google while a live call is open, which the enable control states.
- In the on-device lane, audio never leaves the endpoint: recognition and synthesis run there, and only
  transcript pieces, state events and run requests cross to the engine. "On-device" describes the
  audio path, not just the model.
- The socket is authenticated like every other engine connection, plus Dot's ticket pattern: a
  single-use ticket with a seconds-scale expiry, stored only as a hash, bound to the device proof, the
  call, the chat and the lane, sent as the first message and never in the URL; a bad or late first
  frame closes the socket, and ticket attempts are rate-limited. A network drop resumes by re-ticketing
  the same call, never by replaying the old ticket. Voice, speed and language choices travel in that
  first message too, from an allowlist; an unlisted value is refused, not silently replaced, and
  changing them does not open a second socket.
- Idle and maximum call lengths are capped. A silent microphone warns, then ends the call. A work call
  in flight is not idle.
- The call survives the screen locking on the phone only while the owner started it hands-free; the
  lock-screen surface shows state and an end control, nothing else. (Background audio modes and the
  exact entitlements are an implementation-slice check on device, not assumed here.)

## The `work` contract

The voice model has no tools, no approvals and no Max memory (it does hold session context, under
Google's free-tier terms). Its only way to affect anything is `work(request, on_status) -> str`:

- A live-lane `request` is untrusted transcription, not owner text: Gemini authored it from room audio,
  so a mishearing, a dropped negation, the television or another person in the room can all produce one.
  Voice-sourced runs therefore may not use always-allow rules, and irreversible or external actions
  (sending, deleting, paying, writing memory) need the exact request confirmed on screen first, however
  the chat's approval mode is set. Only the owner's voice is meant to command Max; until speaker
  verification exists and is measured, that limit is carried by the confirmation rule, not by trust.
- `work` is idempotent per turn, capped per turn, timed out, and cancelled when a newer turn supersedes
  it. Partial-speech preparation (task 628) is an explicit allowlist of read-only, non-tainting,
  non-egress steps only: a speculative fetch would taint the chat permanently and a speculative search
  would leak intent, so neither is "reversible preparation".

- `request` starts a normal run in the call's chat with the chat's own provider, model, effort and
  approval mode, marked as voice-sourced. A chat on a provider without tools or memory cannot do work
  by voice; the call says so instead of pretending. Changing provider or approval mode mid-call applies
  from the next turn, never to a run already going. The call's language is chosen at start (Turkish or
  English, mixed technical terms expected); each spoken sentence carries its language to the
  synthesizer, as `ReplySpeaker` already requires. If a run is already going, the request queues behind it or
  steers it by the same rule a typed message follows; voice gets no priority lane around the gate.
- While the run works, `on_status` receives fixed sentences by step kind only ("looking at the page",
  "waiting for your approval"). Step arguments, tool output, error text and the subject of an approval
  never reach the voice model; in the live lane that text would leave the Mac for Google.
- An approval is answered on its card, on screen, never by voice. The bridge cannot approve, and a
  spoken "yes" is conversation, not consent. The call says an approval is waiting and where.
- The answer returns to the voice as a spoken form: code, tables and links dropped, length capped and
  cut at a sentence end (Dot's `answer_line`, about 600 characters). Redacting known secrets is not a
  safety boundary: an answer drawn from mail, a page or a file can carry addresses, codes or other
  people's words that no redaction list knows. In the live lane, an answer from a tainted run is not
  spoken at all; the voice says the answer is in the chat. The same rule covers speaking aloud in a
  room: sensitive answers are read on screen, not announced.
- Dropping the call does not kill the run. The answer lands in the chat. Only the owner's Stop stops
  work, as today.

Taint follows the chat, not the lane. In the on-device lane the transcript is the owner's dictation, as
today; in the live lane it is Gemini's transcription and carries the authority limit above. Anything
read back from a page, mail or file during the run taints by the existing rules, and the spoken status
sentences carry none of it. Spoken answers to the agent's clarifying questions are conversation, never
approval and never a secret: if a `request_secret` card or any credential step opens during a call, the
call mutes and says to type it, and the voice model is instructed never to ask for a code aloud. The
spoken control set is small and named: stop speaking, mute, end the call. Spoken "stop" stops speech;
stopping work stays the on-screen Stop, so a bystander cannot kill a run by shouting. A photo or screen
share into a call is out of scope for the first slices; if it comes, it enters tainted and read-only,
as Dot's "Show Dot" did.

## Turn-taking state machine

One pure state machine in MaxKit decides whose turn it is; the lanes are adapters that feed it events.
It has three orthogonal dimensions, because one enum cannot hold a call where the owner speaks while a
run works and Max speaks status over both:

- **Turn:** `idle`, `starting` (permission, model or session setup), `listening`, `ownerSpeaking`,
  `thinking` (handed over, no audio yet), `maxSpeaking`, `ending`.
- **Work:** `none`, `working`, `approvalWaiting`.
- **Connection:** `connected`, `muted`, `interrupted` (phone call, route lost, another app took the
  microphone), `dropped` (lane or network lost, resume offered).

Rules that hold across the dimensions:

- `listening -> ownerSpeaking` on speech onset after echo cancellation at the endpoint, never on Max's
  own voice. A short pre-roll is kept so the first syllable is not clipped. Endpointing, voice activity
  detection, full-duplex capture with echo cancellation and the spoken-form generator are new
  components with their own tests: today's dictation is push-to-talk with manual finalization, and
  `ReplySpeaker` is playback-only with no ducking, so neither is presented as already solving this.
- `ownerSpeaking -> thinking` when the turn ends: the live lane's turn judge, or the on-device lane's
  endpointing. A cough, a door, or speech clearly addressed to someone else must not end or start a
  turn; that judgement is measured, not assumed (below).
- `thinking -> maxSpeaking` on first reply audio; `maxSpeaking -> listening` when the queue drains.
  `starting`, `thinking` and `working` each have a timeout that ends in a named, owner-actionable
  failure, never in silence.
- **Barge-in:** `maxSpeaking -> ownerSpeaking` when the owner starts talking. Detection and ducking are
  local to the endpoint, because a server round trip cannot meet the ducking budget. Playback ducks
  first, then stops and drops its queue; the unspoken tail is dropped, never resumed, and the
  transcript marks as heard only what the endpoint reports having played. Barge-in while `working`
  stops the status voice, not the run.
- `interrupted` stops speech and drops queues, and nothing resumes on its own: the call returns to
  `listening` only on the owner's tap, never on a spoken resume that anyone in the room could give.
  This matches `ReplySpeaker`'s hold-back rule today.
- Every transition is logged as counts and durations only, never words. A call that heard nothing, a
  silent microphone and a lane that never answered each end with a distinct reason (Dot's tally
  verdicts), not a generic failure.

The state machine is Max's even where Cadence does the listening: Dot delegated turn-taking to Cadence
with no test or measurement of its own in the Dot tree, and Max does not inherit a black box for the
one behaviour a call is judged by. The slice that wires the live lane pins the Cadence contract
(events, timing, barge-in behaviour) with tests against a fake, pins the Gemini model name and the
cadence-voice version with hashes, and measures the real thing on device; a fake pins the assumed
contract, not Cadence's behaviour, so the device measurement is the gate.

## Latency budget

Budgets are acceptance criteria for the voice slices, measured on the owner's devices, p50 and p95,
from the last owner speech frame to first reply audio:

- Acknowledgement and answer are budgeted separately: for a `work` call the first audio is an
  acknowledgement, and the answer arrives when the run does. Live lane acknowledgement: at most 1.0 s
  p50 and 1.5 s p95 from the last owner speech frame, which includes endpointing silence, the
  phone-to-Mac relay and playback start; Cadence's ~0.6 s was measured after hand-over, so it is a
  component figure, not this budget, and is cited as unverified until re-measured on the owner's
  devices and network with a sample size. Ducking on barge-in at most 250 ms by local detection
  (Cadence measured 200–220 ms); full stop of playback at most 400 ms.
- On-device lane acknowledgement: at most 1.5 s p95. Dot's local-pipeline measurements (M4, synthetic
  speech) put the speech components at roughly 60–85 ms of a 638–666 ms prepared total; a real run's
  first sentence is not Dot's 330 ms placeholder, so Max re-measures with its real run path instead of
  inheriting those numbers.
- The engine's event loop is watched during a call (Dot's lag sampler): p99 lag over 50 ms is a bug
  report, not a shrug, because a stalled loop is heard as a stalled call.
- "Thinking" is never silent past the budget: if first audio will miss it, the call shows and, in the
  live lane, says one fixed working sentence. Dead air reads as a dropped call.

## Privacy

- What leaves the Mac in the live lane, in full: microphone audio while unmuted, the voice model's
  system instructions, the spoken-form answers and fixed status sentences it is given, and the session
  context Google holds. It receives no chat history, no memory and no tool output. In the on-device
  lane nothing leaves the endpoint except transcript, state and run requests to the owner's own engine.
- The live lane is off until the owner turns it on, on the Mac, with the free-tier data use stated in
  that control, sourced and dated. The phone cannot enable it. Quota, billing ceiling and what happens
  when the free tier ends are stated beside the key, because a key later upgraded to a paid project
  bills silently otherwise.
- Raw audio is never stored. The transcript is stored in the chat like typed messages, written off the
  call's critical path; the owner's line grows as it is heard, Max's as it is spoken.
- Logs carry counters, durations and verdicts only. No transcript text, no audio, no key material, in
  any log, at any level.
- The on-device lane needs no speech-recognition authorization prompt: the on-device transcriber does
  not send speech to Apple, and the prompt would wrongly say it does (the existing dictation rule).
  Microphone permission is asked at first use, on the device that will listen.
- Readiness is one ordered answer the owner can act on: lane off, no key, key refused, quota
  exhausted, microphone denied, dictation model not downloaded, engine unreachable or Mac asleep, no
  network, already in a call (and where). The first true reason is the one shown, in one place.

## The call screen

One screen on the iPhone and the Mac in the same PR, per the app rule; the Mac part follows
`docs/mac-design.md`, not a stretched phone screen. It shows, each in exactly one place: whose turn it
is, the live caption of the current turn, the lane in use, mute, and end. Working state and a waiting
approval are shown as state, not as a second transcript; the chat behind it holds the words. "Always
read replies" and re-listening after a reply (task 458) are the same loop with the call screen closed,
and share this state machine rather than growing a second one.

## Slices, in order

1. This note, reviewed by the lead. No code.
2. The pure turn-taking state machine in MaxKit with tests, endpointing and full-duplex audio with echo
   cancellation, plus the on-device lane over the existing dictation and `ReplySpeaker`: a call that
   works end to end on both platforms with no key, local to the endpoint, with the transcript written
   through the existing chat path. Device check in English and Turkish; a Simulator cannot validate a
   microphone, echo cancellation or barge-in.
3. The engine call session: ticket, caps, tally and verdicts, call binding and lease, transcript
   writing, the `work` bridge into a normal run with its authority limit. Still on-device audio only,
   so this slice moves events and transcript, not PCM.
4. The live lane: cadence-voice as a pinned dependency (the dependency decision, including platform
   coverage, is made in that slice, not inherited from Dot's git-rev pin), Keychain key through
   `request_secret`, the enable control with the free-tier notice, measured barge-in and latency on
   device.
5. Partial-speech preparation with task 628, once the live lane measures well enough to trust.

Open for the lead: whether the on-device lane ships before the live lane or only as its fallback; the
spoken-answer length cap; and whether a call may start from a schedule or only from the owner's hand
(this note assumes only the owner's hand).
