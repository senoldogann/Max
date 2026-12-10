# Mac–iPhone link over Tailscale: live streaming and voice

- Status: research, for the architecture decision (Task 4)
- Date: 2026-12-10
- Base: `origin/main` at `a57b9ba8b01e3ca9b6779ca4f476c3d25fe4740f`
- Scope: how the iPhone app talks to the Mac (the Mac runs the agent;
  the phone is a remote), how the agent's live screen/browser reaches
  the phone, how the phone is notified, and how voice works.
- What this is not: product code. No Tailscale settings were changed
  while researching. Nothing here was measured on a Mac or iPhone in
  this environment; latency and bandwidth figures are cited from the
  sources in §7, not our own benchmarks.

## TL;DR — recommendation

1. **Transport: one WebSocket over the tailnet, addressed by MagicDNS
   name with the stable `100.x` address as fallback.** The Mac runs a
   small local server bound to its tailnet interface only. The phone
   connects to `wss://<mac>.<tailnet>.ts.net` (or the `100.x` address).
   No Funnel, no public port, no cloud relay of our own. Pair once
   with a code shown on the Mac; the phone stores a long-lived,
   per-device token in the Keychain, the Mac stores its hash. The
   tailnet is the network boundary, the pairing token is the app
   boundary — do not rely on either one alone.
2. **Live view: WebRTC with H.264, signalled over that same
   WebSocket.** Capture with ScreenCaptureKit, encode with the
   hardware VideoToolbox H.264 encoder, decode on the phone with
   VideoToolbox. Stream only while the Live view is open, cap at
   1080p/30 fps (720p on cellular/relay), drop stale frames. Keep
   H.264-over-WebSocket as the fallback if WebRTC signalling proves
   brittle; MJPEG only as a debug fallback.
3. **Notifications: APNs sent by the Mac itself, token-based
   (`.p8` JWT), with the WebSocket as the primary path while the
   phone is connected.** APNs is for the phone being backgrounded,
   closed, or off the tailnet. Approvals are never completed by the
   push alone; tapping Approve opens the app, which confirms over
   the authenticated tailnet channel.
4. **Voice: transcribe and speak on the device that captured the
   audio.** iPhone dictation uses SpeechAnalyzer (iOS/macOS 26) on
   device; the phone sends text, not audio, over the tailnet. The
   Mac's reply is spoken on the phone by AVSpeechSynthesizer.
   **Push-to-talk (hold/tap) is the v1 default.** Always-on /
   wake-word listening is deferred to v2: Apple gives third-party
   apps no custom wake-word API, and background-mic listening is
   the highest App Store and battery risk in this whole design.

The rest of this document is the evidence for those four calls.

---

## 1. Transport over a Tailscale tailnet

### 1.1 What the tailnet gives us for free

Tailscale is a mesh VPN built on WireGuard. Each device gets a
stable private address in `100.64.0.0/10` and, with MagicDNS, a
stable name such as `mac.<tailnet>.ts.net` that resolves wherever
the device is — home Wi-Fi, hotel Wi-Fi, or cellular. The
coordination server only exchanges public keys and endpoint
information; traffic itself goes directly between devices whenever
the network allows it, and does not pass through Tailscale's
servers. When a direct UDP path cannot be established, traffic
falls back to a DERP relay (Designated Encrypted Relay for
Packets). DERP forwards already-encrypted WireGuard packets over
HTTPS/TCP 443; because private keys never leave the device that
generated them, a DERP server cannot decrypt what it forwards —
it can only drop, delay, or observe metadata (who talks to whom,
when, how much). Sources: [Tailscale tutorial / MagicDNS and
100.x addresses](https://www.sretoolkit.com/blog/post/tailscale-tutoroal-vpn/),
[DERP relay security](https://www.ssdnodes.com/learn/is-tailscale-secure),
[NAT traversal, STUN, DERP, and peer relays](https://tailscale.nixfred.com/learn/nat-traversal).

Consequences for Max:

- **No public exposure by construction.** Nothing is port-forwarded,
  no public IP or DNS name of ours exists, and Funnel is explicitly
  out of scope. The Mac's server binds to the tailnet interface
  (its `100.x` address) only, never `0.0.0.0`.
- **Discovery is a solved problem.** The phone does not need to
  scan the LAN, do mDNS/Bonjour discovery, or remember an IP that
  changes. It connects to the Mac's MagicDNS name. The `100.x`
  address is the fallback when DNS fails (that distinction — name
  fails but IP works — is the fastest way to tell a naming problem
  from a network problem).
- **LAN is an optimisation, not a v1 requirement.** On the same
  Wi-Fi the tailnet path already works; a direct LAN path (Bonjour
  + local IP) would shave a few milliseconds and avoid DERP, but
  it adds a second discovery and addressing path to test and to
  secure. Ship tailnet-only first; revisit LAN-direct only if
  measured tailnet latency on the same Wi-Fi is a problem.

### 1.2 Protocol: WebSocket first, gRPC a distant second

| Option | Fit for Max |
| --- | --- |
| **HTTPS + WebSocket (JSON)** | **Recommended.** One long-lived connection carries commands (phone → Mac), events and agent output (Mac → phone), and WebRTC signalling (§2). Every platform has a mature client; debugging is `curl` + a log line. Head-of-line blocking under packet loss is the real cost, and it is acceptable for control traffic. |
| **HTTP/2 or gRPC** | Strong typing and streaming are attractive, but they add a schema/codegen toolchain, a second port or path, and iOS/macOS client ceremony for a two-node, single-user system. Revisit only if the message surface grows past ~50 message types or a second client (e.g. a web UI) needs the same API. |
| **Raw TCP / custom binary** | Fastest to reason about for video (§2), worst for everything else. Keep binary framing inside the video path, not as the control protocol. |
| **Tailscale Serve (`tailscale serve`)** | A tempting shortcut: it publishes a local port as `https://<mac>.<tailnet>.ts.net` with an automatically provisioned, browser-trusted TLS certificate, tailnet-only. It also terminates TLS in `tailscaled` and adds identity headers (`Tailscale-User-Login`, etc.) to requests. It is a reasonable alternative to managing our own certificate (see §1.3), but it is a deployment dependency: the server only exists while `tailscale serve --bg` is configured, and it couples the app to the Tailscale CLI state. Prefer a self-contained server (§1.3) for v1; Serve remains the fallback if certificate management becomes painful. Sources: [Tailscale Serve (private service sharing)](https://github.com/tailscale/tailscale-skill/blob/HEAD/skills/tailscale/references/sharing-and-publishing.md), [serve vs funnel](https://www.ssdnodes.com/learn/tailscale-serve-vs-funnel). |

### 1.3 TLS and authentication — two layers, both required

**Layer 1 — the tailnet.** Only devices on the tailnet can reach
the Mac's server at all. That is a real boundary, but it is not
enough on its own: the tailnet may one day hold other devices or
another user, and a compromised or borrowed device on the tailnet
should not be able to drive the agent.

**Layer 2 — app pairing.** Pair once, in person, with a code:

1. On the Mac, Max shows a short pairing code (and/or QR code
   encoding a one-time secret) in its UI.
2. On the phone, the user enters/scans it. The phone generates a
   random per-device token, sends it over the tailnet together
   with the one-time secret, and the Mac stores only a hash.
3. Every WebSocket connection then presents the token (e.g.
   `Authorization: Bearer <token>` on the HTTP upgrade). The Mac
   rejects unknown tokens, and the user can revoke a phone from
   the Mac's UI. Tokens never leave the tailnet and are stored in
   the Keychain on both ends.

For TLS on the WebSocket itself, two honest options:

- **(a) Direct `wss://` to the MagicDNS name / `100.x` address
  with a self-signed certificate pinned by the iPhone app.**
  No dependency on Tailscale Serve, no public CA involved.
  Pinning means the phone trusts exactly one certificate, which
  is the right shape for a two-node system. Rotation is a pairing
  event: the Mac generates a new certificate, the phone re-pins
  on next pairing.
- **(b) `tailscale serve --bg` in front of the local server.**
  Tailscale issues a trusted `ts.net` certificate automatically,
  so no pinning is needed. Cost: the Serve configuration is
  state outside the app, and TLS terminates in `tailscaled`
  before the app sees the request.

Recommend **(a) for v1** — fewer moving parts, no CLI state to
keep in sync — with (b) documented as the escape hatch.

What **not** to do: no password login, no shared static secret
baked into the app, no token in a URL query string (URLs are
logged), and no trusting a connection merely because it arrived
over the tailnet.

### 1.4 When the phone is off the tailnet

This is a designed state, not an error to paper over:

- **Tailscale off / not signed in on the phone.** The phone
  cannot resolve the MagicDNS name or reach `100.x`. The app
  must say so plainly ("Tailscale is off — turn it on, or connect
  to the Mac's Wi-Fi") and offer a button that opens the
  Tailscale app. It must not silently fall back to any public
  endpoint — there is none, by design. This matches how
  existing Tailscale-backed remote apps behave: they detect the
  missing tailnet interface and ask the user to turn it on.
  Source: [Tailscale troubleshooting (PocketCtrl)](https://www.pocketctrl.com/help/tailscale).
- **Tailscale on, but the Mac is unreachable** (asleep, off,
  key expired, or behind a network that blocks UDP and forces a
  slow DERP path). The app shows the Mac as offline with the
  last-seen time and the most likely cause it can tell apart
  (no route vs. timeout vs. auth rejection). It retries with
  back-off; it does not queue commands indefinitely. Commands
  that need the Mac (run a task, approve) fail visibly; commands
  that do not (read cached state, dictate a note to send later)
  are queued locally and marked as unsent.
- **Mac key expiry — the silent killer.** Device keys expire
  by default after 180 days; when a key expires the Mac drops
  off the tailnet until someone signs in again at the machine.
  For the Mac that runs the agent, disable key expiry in the
  Tailscale admin console (Machines → device → Disable key
  expiry). This is a human step in setup, not something the app
  can do for itself. The Mac should also surface its key-expiry
  date in its own UI so the owner sees it coming. Sources:
  [Tailscale key expiry](https://github.com/tailscale/tailscale-skill/blob/HEAD/skills/tailscale/references/common-tasks.md),
  [Mac mini home-server walkthrough](https://github.com/davidheryanto/etc/blob/HEAD/tailscale.md).
- **Mac asleep / FileVault locked.** Tailscale and the agent
  cannot run before the user logs in after a reboot. Max's
  setup documentation must say this plainly and offer the
  owner's choice (stay logged in vs. FileVault + manual login),
  not hide it. The phone's "Mac offline" state is the user-visible
  consequence.
- **DERP-only path.** If direct UDP is blocked, the connection
  still works over DERP, with higher latency and lower
  throughput. The app should show a degraded-connection
  indicator (direct vs. relayed, from `tailscale status` on the
  Mac side) and drop the video stream to 720p (§2) before it
  drops the control channel.

### 1.5 Transport decisions (for the architecture decision)

- D1: One WebSocket over the tailnet for control, events, and
  signalling. No public endpoint, no Funnel.
- D2: MagicDNS name primary, `100.x` fallback, tailnet-only
  addressing in v1.
- D3: Pairing token per device + pinned TLS; tailnet membership
  alone is not authentication.
- D4: Off-tailnet is a first-class, visibly explained state.
  No silent fallback, no queued-forever commands.
- D5: Disable key expiry on the Mac; surface the expiry date
  in the Mac UI.

---

## 2. Streaming the agent's live screen / browser to the phone

### 2.1 What is actually being streamed

The agent works on the Mac — in apps and in the browser. The
phone shows what the agent is doing, so the owner can watch,
interrupt, or approve. Two candidate pictures:

- **(a) The Mac's screen (or the browser window).** One picture,
  whatever the agent is doing. The owner sees the real UI.
- **(b) A DOM / accessibility-tree rendering of the browser.**
  Sharper text, cheaper to send, but it only covers the browser,
  needs a second rendering path, and diverges from what the
  agent actually sees.

Recommend **(a)**: capture the display (or the browser window)
as video. It is one pipeline for every task, and it is what the
agent itself is looking at. Text sharpness is a resolution and
bitrate question (§2.4), not a reason to build a second renderer.

### 2.2 Capture and encode on the Mac

- **Capture: ScreenCaptureKit** (`SCStream`, macOS 12.3+,
  mature on macOS 13+). It delivers display/window frames as
  `CVPixelBuffer`s, with change-only delivery so a static screen
  costs almost nothing.
- **Encode: VideoToolbox hardware H.264** on Apple Silicon.
  Hardware encode is the whole game here: a software encoder
  would burn CPU the agent needs, and add latency. Configure
  for low latency — real-time mode, at most 1–2 frames in
  flight, 1 reference frame (the default of ~11–15 reference
  frames makes hardware decoders buffer 20+ frames before
  output, adding hundreds of milliseconds). Drop stale frames
  instead of queueing them: the encoder always takes the newest
  frame. Sources: [macOS to iPhone VR desktop streaming
  (ScreenCaptureKit → VideoToolbox → Metal)](https://justwaters.github.io/vrOS/),
  [H.264 screen streaming notes (1 reference frame, ~40 ms
  decoder latency)](https://ligarview.rizkykurniawan.id/docs/how-it-works),
  [ScreenCaptureKit + VideoToolbox recorder](https://github.com/penguinpecker/free-mac-screen-recorder).
- **Audio:** none in v1. The live view is silent video; voice
  is a separate channel (§4). Adding system audio doubles the
  sync problem for no v1 benefit.

### 2.3 The three transports, compared

|  | WebRTC (H.264) | H.264 over WebSocket | JPEG / MJPEG frames |
| --- | --- | --- | --- |
| Typical latency | 60–300 ms glass-to-glass | 100–300 ms | 200–500 ms |
| Bandwidth (720p/1080p) | ~1–3 Mbps, adaptive | ~2–10 Mbps, no adaptation | 10–50 Mbps |
| Decode on iPhone | Hardware (VideoToolbox), mature jitter buffer | Hardware via VideoToolbox / `VideoDecoder`-style path in a native app; custom framing code | Trivial (`UIImage` per frame) |
| Behaviour under loss | Congestion control adapts bitrate; a lost reference frame costs a keyframe request and a freeze | TCP retransmits in order — one lost packet stalls everything behind it (head-of-line blocking) | Intra-only: no reference frames to lose, no freeze; just a late frame |
| Complexity | Highest: signalling (SDP offer/answer, ICE candidates), but over a tailnet ICE is nearly trivial — no STUN/TURN server of ours is needed, the two peers already know each other's tailnet addresses, and DERP is not a TURN server | Lowest: one connection we already have (§1), length-prefixed Annex-B frames | Lowest of all, and the worst in every other column |
| Audio | Carries it, when we want it | No | No |

Numbers are cited, not measured here: a WebRTC/WHEP robot
stream measured p50 66–69 ms (Mac) and ~33–43 ms to decode on a
phone, at ~1.3–1.5 Mbps and 30 fps, while MJPEG at 640×480
measured ~229 ms and ~5.6 Mbps per viewer; a KVM comparison
table puts MJPEG at 200–500 ms / 10–50 Mbps, H.264-over-WebSocket
at 100–300 ms / 2–10 Mbps, and H.264-over-WebRTC at ~60 ms /
1–5 Mbps. Sources: [WebRTC vs H.264 WebSocket vs MJPEG
(measured table)](https://discourse.openrobotics.org/t/robot-stream-low-latency-webrtc-video-nav2-teleop-for-ros-2-in-flutter-deadman-protected-open-source/60233),
[streaming modes (MJPEG / H.264 Direct / H.264 WebRTC)](https://deepwiki.com/sipeed/NanoKVM-Pro/3.1.2-streaming-modes),
[WebRTC live screen streaming](https://sanderyaz.com/en/blog/webrtc-device-screen-streaming/),
[WebRTC vs WebSocket for video (loss behaviour)](https://api.windflow.online/guides/stream-video-diffusion-webrtc-websocket).

### 2.4 Recommendation: WebRTC first, WebSocket fallback

**Primary: WebRTC with H.264.** It is the only option that is
simultaneously low-latency, adaptive to the network, and
hardware-decoded on the phone. The usual WebRTC objection —
signalling and NAT traversal complexity — is mostly dissolved
by the tailnet: the signalling channel is the WebSocket from
§1, and the peers already have stable, reachable addresses, so
there is no STUN/TURN infrastructure to run. That is the key
interaction between §1 and §2: the tailnet makes WebRTC cheap.

**Fallback: H.264 over the same WebSocket.** If WebRTC
signalling proves brittle in practice (or a future client is a
plain web view without WebRTC), the same encoder output can be
sent as length-prefixed Annex-B frames over the control
WebSocket, decoded on the phone with VideoToolbox. Same
capture, same encoder, different packetisation — so the
fallback is a small amount of code, not a second pipeline.
Accept its head-of-line blocking: on a clean tailnet it rarely
bites, and on a lossy path the app degrades to a lower frame
rate rather than fighting TCP.

**MJPEG: debug only.** Useful for a single still frame ("show
me the screen now") and for debugging, never as the live
stream. At 10–50 Mbps it is the most expensive option on
cellular and the worst on battery.

### 2.5 Battery, quality, and when to stream

- **Stream only while the Live view is open.** No background
  video. When the phone backgrounds the app or the user leaves
  the Live view, the Mac stops encoding within a second.
  Encoding a static screen costs little (ScreenCaptureKit
  delivers change-only frames), but encoding a moving screen
  at 1080p/60 costs real CPU/GPU and battery on both ends.
- **Cap the picture.** Default 720p at 15 fps for "what is the
  agent doing"; 1080p at 30 fps only on Wi-Fi/direct with the
  user explicitly choosing it. Text at 720p is readable for
  monitoring; 1080p is for reading small text. Never 60 fps in
  v1 — it doubles the encode/decode work for a monitoring view.
- **Adapt, don't buffer.** If the network degrades, drop the
  frame rate and bitrate first, then the resolution. Never let
  frames queue: a queued frame is latency the user feels as
  the agent "not responding".
- **Phone-side decode is hardware.** VideoToolbox decode on
  iPhone is cheap; the battery cost is dominated by the radio
  (cellular vs. Wi-Fi), the display, and keeping the app
  foreground — not the decoder. That is another reason to cap
  resolution: fewer bytes over the radio beats a marginally
  sharper picture.
- **Browser live view is the same pipeline.** The browser is
  a window; ScreenCaptureKit captures it like any other window.
  Do not build a separate browser-streaming path in v1 (that
  is the sibling research task's area — coordinate with it, but
  do not duplicate it).

### 2.6 Streaming decisions

- D6: WebRTC/H.264 primary, H.264-over-WebSocket fallback,
  MJPEG debug-only.
- D7: ScreenCaptureKit + hardware VideoToolbox H.264, 1
  reference frame, drop stale frames.
- D8: Stream only while Live view is open; 720p/15 fps default,
  1080p/30 fps maximum in v1; adapt bitrate before buffering.

---

## 3. Notifications to the phone

### 3.1 The two paths, and which is primary

| Path | When it works | Latency |
| --- | --- | --- |
| **WebSocket event (§1)** | Phone app open (or backgrounded with a live socket, briefly) and on the tailnet | ~instant |
| **APNs push** | Phone backgrounded, app closed, or phone off the tailnet — as long as it has internet | Seconds, best-effort |

The WebSocket is primary whenever it is alive. APNs exists for
exactly the cases the WebSocket cannot cover. Design the
notification as one event with two deliveries, not two different
systems: the Mac emits `task.finished` / `approval.needed`
once; the delivery layer sends it over the socket if connected,
and via APNs otherwise (deduplicated by event id on the phone).

### 3.2 APNs from a personal Mac — yes, with one paid account

APNs is Apple's push gateway. The provider — in Max's case,
the Mac itself — sends an HTTP/2 POST with a JSON payload to
`api.push.apple.com:443` (production) or
`api.sandbox.push.apple.com:443` (development). APNs validates
the request, then delivers it to the device identified by its
device token. If the device cannot be reached immediately, APNs
may store the notification for up to 30 days (depending on
`apns-expiration`). Delivery is best-effort: APNs may reorder
notifications. Source: [Sending notification requests to
APNs](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns).

What the Mac-as-provider needs:

- **A paid Apple Developer Program membership.** The iPhone
  app needs the Push Notifications capability and the
  `aps-environment` entitlement, which comes from a provisioning
  profile; an ad-hoc signed app cannot receive pushes. This is
  a real cost and a real setup step, and it is the only
  third-party-free way to wake a closed iPhone app. There is no
  way to send a remote notification to iOS without APNs.
- **Token-based authentication (`.p8` key).** One signing key
  works for all apps under the team and never expires unless
  revoked; certificates are per-app and expire annually. The
  Mac signs a JWT (ES256, `iss` = Team ID, `kid` = Key ID,
  `iat` = now) and caches it for up to 60 minutes — Apple
  rate-limits minting, so do not mint one per notification.
  The `.p8` key lives on the Mac (Keychain / a file only the
  user can read), is never committed, and is never sent to the
  phone. Sources: [Sending notification requests to
  APNs](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns),
  [APNs provider authentication tokens](https://developer.apple.com/library/archive/documentation/NetworkingInternet/Conceptual/RemoteNotificationsPG/CommunicatingwithAPNs.html).
- **The phone's device token.** The iPhone app registers with
  APNs on launch and sends its token to the Mac over the
  tailnet, every launch — tokens rotate when the user restores
  a backup, reinstalls, or updates the OS. The Mac stores the
  token against the paired phone. On a `410 (Unregistered)`
  response, delete the token immediately; sending to stale
  tokens wastes quota and can trigger throttling.
- **Payload discipline.** 4 KB limit for regular notifications.
  `aps` carries alert text, badge, and sound; custom data
  (event id, task id, deep link) rides outside `aps`. Keep the
  payload minimal — the phone fetches the details over the
  tailnet when the user taps.

### 3.3 Approvals need more than a push

A "task needs approval" notification is a security decision,
not just a message:

- The push carries a category with Approve / Deny actions.
- Tapping an action **does not approve anything by itself.**
  It opens (or wakes) the app, which then confirms over the
  authenticated WebSocket (§1.3) — with the pairing token, over
  the tailnet. That confirmation is the approval; the push was
  only the tap on the shoulder.
- Why: a push payload can be replayed, and APNs delivery is
  best-effort and unordered. An approval executed from a stale
  or replayed push would be a real failure mode for an agent
  that can act on the owner's computer.
- Time-box approvals: an approval request expires (e.g. 15
  minutes, configurable). After expiry the agent does not act;
  it reports that approval lapsed and asks again or proceeds
  with the safe default.

### 3.4 What APNs cannot do, and the fallbacks

- **No internet on the phone at all** (airplane mode, dead
  zone): nothing can reach it. The Mac queues the event; the
  phone sees it when it reconnects, over the socket or as a
  stored APNs notification within its expiry window.
- **Mac offline:** the Mac cannot send anything. The phone
  shows the last-known state and the Mac's last-seen time (§1.4).
  There is no cloud queue of ours to fall back to — that is the
  price of the no-public-exposure design, and it is the right
  price for a personal assistant.
- **Focus / Low Power Mode:** iOS may delay or silence
  notifications. Time-sensitive approval notifications should
  use the appropriate interruption level, and the Mac should
  not assume a push was seen. The agent's safe default on
  no-approval is to not act.

### 3.5 Notification decisions

- D9: One event, two deliveries — WebSocket primary, APNs
  from the Mac as the backgrounded/off-tailnet path.
- D10: APNs token-based (`.p8`), Mac as provider; paid
  Developer Program membership is a required setup step.
- D11: Approvals are confirmed over the authenticated tailnet
  channel, never by the push alone; approvals expire.

---

## 4. Voice

### 4.1 Two directions, two different problems

- **Dictation / commands (phone → Mac):** the user speaks,
  the words become text, the text becomes a command or a
  message to the agent.
- **Spoken conversation (Mac → phone, and back):** the agent
  replies out loud, the user answers out loud, in something
  close to real time.

Both directions share one principle: **transcribe and speak on
the device that captured the audio, and send text over the
tailnet, not audio.** Audio is large, latency-sensitive, and
private; text is small and easy to log, display, and correct.

### 4.2 Speech-to-text: SpeechAnalyzer first, SFSpeechRecognizer as fallback

Apple's Speech framework now has two generations:

|  | SpeechAnalyzer (iOS/macOS 26) | SFSpeechRecognizer (iOS 10+) |
| --- | --- | --- |
| Runs | Entirely on device, no server path | On device or Apple servers, depending on device/locale |
| Built for | Long-form audio: lectures, meetings, conversations | Short dictation |
| Session limit | Hours (no 60-second ceiling) | ~60 seconds per request |
| Model | New on-device model; system-managed, downloaded on first use, then offline | Siri-era model |
| Language management | Automatic per-locale assets | User adds languages |
| Custom vocabulary | `DictationTranscriber` takes contextual strings (up to 100 phrases); long-form `SpeechTranscriber` does not | Yes |
| Availability | iOS 26 / macOS 26 only | iOS 10+, broad installed base |

Sources: [Apple SpeechAnalyzer vs SFSpeechRecognizer](https://www.transcribex.io/models/apple-on-device/),
[SpeechAnalyzer vs SFSpeechRecognizer (modules, on-device, long-form)](https://blakecrosley.com/blog/speech-framework-vs-sfspeechrecognizer),
[SpeechAnalyzer iOS 26 Swift guide](https://swiftcrafted.dev/article/speechanalyzer-speechtranscriber-ios-26-swift),
[Speech skill: SpeechAnalyzer/SFSpeechRecognizer, AVSpeechSynthesizer](https://github.com/ichintansoni/skills-master/blob/HEAD/plugins/skills-master-apple-code/skills/speech/SKILL.md).

Recommendations:

- **Target iOS 26 / macOS 26 as the floor for voice, and use
  SpeechAnalyzer with `SpeechTranscriber` for conversation and
  `DictationTranscriber` for short commands.** The on-device-only
  property is the point: a personal assistant's voice should not
  leave the device to be transcribed. The long-form support
  also removes the 60-second cliff that made SFSpeechRecognizer
  unsuitable for spoken conversation.
- **Keep SFSpeechRecognizer as the fallback** for older OS
  versions (if Max ever supports them) and for the one gap that
  matters: long-form transcription with custom vocabulary
  (names of the owner's projects, people, and places).
  When using it, set `requiresOnDeviceRecognition = true`
  after checking `supportsOnDeviceRecognition` — otherwise
  audio may go to Apple's servers.
- **First-use model download is a setup moment.** The Speech
  model is fetched the first time it is needed and stored by
  the system. The app must handle "model not downloaded yet"
  gracefully (show progress, offer to download on Wi-Fi) and
  never block the first dictation on a silent download.
- **Permissions are two prompts, both mandatory:**
  `NSSpeechRecognitionUsageDescription` and
  `NSMicrophoneUsageDescription`. Request both up front; the
  app crashes at the prompt without them.
- **Where transcription happens:** on the iPhone, for audio
  captured on the iPhone. Do not stream microphone audio to
  the Mac to transcribe it there — it adds network latency,
  burns battery on the radio, and sends the most private data
  Max ever handles across the network for no benefit. The Mac
  transcribes audio captured on the Mac (its own microphone,
  for a desktop conversation mode) with the same API.

### 4.3 Text-to-speech: AVSpeechSynthesizer

- **AVSpeechSynthesizer is the v1 TTS.** System voices, a few
  lines of code, no model files to manage, SSML support for
  pauses/rate/pitch on iOS 17+ / macOS Sonoma+. Speak the
  agent's reply on the phone, where the user is listening.
  Source: [Extend Speech Synthesis with personal and custom
  voices (SSML, Personal Voice)](https://wwdc-quick-look.swiftgg.team/en/articles/wwdc2023-10033/).
- **Personal Voice is an option, not a default.** The user can
  record phrases and the device generates a synthetic voice
  that sounds like them, entirely on device. It is an
  accessibility feature, gated by a separate authorisation
  request, and intended primarily for augmentative
  communication — treat it as an opt-in voice choice, not as
  voice cloning infrastructure. Max must never enrol, export,
  or control a Personal Voice behind the user's back.
- **Do not stream TTS audio from the Mac to the phone.**
  Synthesise on the phone from the text the Mac sent. Same
  argument as §4.2, in reverse: text is small, audio is not,
  and the phone already has the voices.

### 4.4 Push-to-talk vs. always-on

|  | Push-to-talk (hold / tap) | Always-on / wake word |
| --- | --- | --- |
| Activation | Explicit: hold a button, or tap to start/stop | Continuous listening for a word, or continuous transcription |
| Latency | ~0 ms detection overhead — the pipeline fires on release | Wake-word detection window + VAD silence padding; a mis-tuned end-of-speech detector can add 300–800 ms of dead air |
| Battery / CPU | No background CPU at all | A dedicated on-device wake-word engine can run at <4% of one CPU core; full ASR listening is far more expensive (6–8 hours vs. 10–15 hours in one comparison) |
| False activations | Zero | Best on-device engines report <1 false alarm per 10 hours of background speech; cloud ASR listening is worse |
| iOS background mic | Not required | Requires `UIBackgroundModes: audio` + an always-active `AVAudioSession`; App Store review scrutinises background audio for voice recognition (as opposed to playback/VoIP) heavily, and the green microphone dot is always visible |
| Privacy | The user decides when the mic is open | The mic is open by definition; the app must prove — in UI and in behaviour — that audio never leaves the device |
| Wake word | Not needed | **Apple provides no API for a custom wake word.** Siri's wake word is reserved to the OS. A third-party wake word means a third-party engine (e.g. Porcupine) or a custom Core ML model, plus the background-audio work above |

Sources: [Push-to-talk vs wake word (latency, battery, false
activations)](https://codenamejo.com/blog/push-to-talk-vs-wake-word-activation-hands-free-mobile-2026),
[iOS speech recognition landscape (no custom wake word, no
standalone VAD in Apple's APIs)](https://picovoice.ai/blog/ios-speech-recognition/),
[iOS background audio constraints](https://www.signaltrace.wiki/voice-activated-help/TechnicalConstraints/iOS-Background-Audio-Constraints).

**Recommendation: push-to-talk is the v1 default, and the
only voice mode in v1.**

- Hold-to-talk for commands, tap-to-talk for a conversation
  turn, with `SpeechDetector` (voice activity detection) ending
  the turn on silence so the user does not have to time the
  release perfectly.
- Show live partial transcription while the user speaks
  (SpeechAnalyzer delivers volatile partial results), so the
  user sees what was heard before it is sent.
- Defer always-on to v2, and only after push-to-talk latency
  is proven. The v2 design would be: an on-device wake-word
  engine (third-party, e.g. Porcupine, or a small Core ML
  model), gated to foreground + a user-visible "listening"
  state, with background listening as a separate, explicitly
  opted-in feature that accepts the App Store review risk.
  Do not promise hands-free in v1.

### 4.5 Conversational latency budget

Natural conversation tolerates roughly 700 ms from the end of
the user's speech to the start of the agent's spoken reply;
beyond ~1 second it feels like a bad phone line. That budget
is consumed by: transport (~100 ms on the tailnet), STT
(~200 ms, streaming partials help), model time-to-first-token
(~200 ms), and TTS time-to-first-audio (~200 ms). The
architecture in this document protects that budget in three
places: on-device STT/TTS (no cloud round trip), text — not
audio — over the tailnet, and streaming partials (show the
transcript as it arrives; start synthesis on the first
sentence, not the whole reply). If any one of those three is
lost, the budget is lost with it.

### 4.6 Voice decisions

- D12: SpeechAnalyzer (OS 26) primary, SFSpeechRecognizer
  fallback; transcribe on the capturing device; send text,
  not audio.
- D13: AVSpeechSynthesizer on the phone for replies;
  Personal Voice opt-in only.
- D14: Push-to-talk in v1; always-on / wake word deferred
  to v2, with no custom wake word from Apple to build on.

---

## 5. Recommended architecture (summary)

```
iPhone (remote)                          Mac (agent host)
┌──────────────────────┐                 ┌──────────────────────────┐
│ Max iOS app          │                 │ Max macOS app / agent    │
│                      │                 │                          │
│ SpeechAnalyzer  ──┐  │                 │  Agent (Claude sub. /    │
│  (on-device STT)   │  │                 │   OpenCode Go API)       │
│ AVSpeechSynth ───┘  │                 │        │                 │
│  (on-device TTS)    │                 │        ▼                 │
│                      │  WebSocket over │  ScreenCaptureKit ──┐   │
│ Live view (WebRTC/   │  Tailscale      │  VideoToolbox H.264 ─┼─► │
│  VideoToolbox) ◄─────┼─────────────────┤  WebRTC (signalled   │   │
│                      │  MagicDNS name  │   over the WebSocket) │   │
│ Pairing token        │  + pinned TLS   │                          │
│  (Keychain)          │                 │  APNs provider ────────┼─► Apple APNs ─► iPhone
│                      │                 │  (.p8 JWT, Mac only)   │   (backgrounded/off-tailnet)
└──────────────────────┘                 └──────────────────────────┘
        │                                             │
        └────────── one tailnet, no public ───────────┘
                        exposure, no Funnel
```

One connection (WebSocket) for control, events, and signalling;
one media path (WebRTC) for the live view; one out-of-band path
(APNs) for when the phone cannot be reached; voice kept entirely
on the device that captured it. Nothing in this picture needs a
server of ours, a public port, or a third-party push/voice
service. The two things it does need from the owner are a
Tailscale account with the Mac's key expiry disabled, and a paid
Apple Developer Program membership for APNs.

## 6. Open questions and risks (for t3 / the architecture decision)

1. **Deployment target.** Voice as recommended needs iOS 26 /
   macOS 26. If Max must run on iOS 17/18, SFSpeechRecognizer
   becomes the primary STT and the always-on story gets worse.
   Decide the floor before writing voice code.
2. **Paid Developer Program.** APNs requires it. Confirm the
   owner has (or will get) membership before promising
   background notifications; without it, notifications only work
   while the app is open (WebSocket path).
3. **Mac must stay awake and logged in.** The whole design
   assumes an always-on Mac. FileVault + reboot = manual login
   is a product decision, not a bug to fix later.
4. **DERP latency.** On networks that block UDP, everything
   (control, video, voice signalling) goes over a relay. The
   design degrades gracefully (720p, then audio-only control),
   but the exact latency on a DERP path should be measured
   once a Mac and iPhone are paired — it is the biggest unknown
   in the latency budget.
5. **WebRTC on iOS.** Native WebRTC (not a web view) is the
   assumed client. If the iPhone app is SwiftUI-native, use a
   native WebRTC stack; if it ever becomes a web view, the
   H.264-over-WebSocket fallback (§2.4) becomes the primary.
6. **Approval UX.** §3.3 assumes the owner wants to approve
   from the lock screen. Confirm the approval categories and
   expiry with the owner before building them.
7. **Sibling tasks.** Model providers (Task 1), autonomous
   macOS use (Task 2), and browser automation with live view
   (Task 3) all touch this document's edges — especially the
   browser live view, which should share the §2 pipeline
   rather than build a second one. Coordinate before the
   architecture decision lands.

## 7. Sources

All links below were returned by web search for this research;
no URL was constructed from a domain name.

- Tailscale / tailnet, MagicDNS, 100.x addresses:
  <https://www.sretoolkit.com/blog/post/tailscale-tutoroal-vpn/>
- Tailscale troubleshooting, off-tailnet behaviour:
  <https://www.pocketctrl.com/help/tailscale>
- DERP relay security, end-to-end encryption:
  <https://www.ssdnodes.com/learn/is-tailscale-secure>
- NAT traversal, STUN, DERP, peer relays:
  <https://tailscale.nixfred.com/learn/nat-traversal>
- Tailscale Serve, private sharing, identity headers:
  <https://github.com/tailscale/tailscale-skill/blob/HEAD/skills/tailscale/references/sharing-and-publishing.md>
- Serve vs Funnel:
  <https://www.ssdnodes.com/learn/tailscale-serve-vs-funnel>
- Tailscale key expiry (180 days, disable for servers):
  <https://github.com/tailscale/tailscale-skill/blob/HEAD/skills/tailscale/references/common-tasks.md>
  and <https://github.com/davidheryanto/etc/blob/HEAD/tailscale.md>
- WebRTC / H.264 / MJPEG measured comparison:
  <https://discourse.openrobotics.org/t/robot-stream-low-latency-webrtc-video-nav2-teleop-for-ros-2-in-flutter-deadman-protected-open-source/60233>
- Streaming modes (MJPEG / H.264 Direct / H.264 WebRTC):
  <https://deepwiki.com/sipeed/NanoKVM-Pro/3.1.2-streaming-modes>
- WebRTC live screen streaming:
  <https://sanderyaz.com/en/blog/webrtc-device-screen-streaming/>
- WebRTC vs WebSocket for video, loss behaviour:
  <https://api.windflow.online/guides/stream-video-diffusion-webrtc-websocket>
- ScreenCaptureKit → VideoToolbox → Metal pipeline:
  <https://justwaters.github.io/vrOS/>
- H.264 screen streaming, reference frames and latency:
  <https://ligarview.rizkykurniawan.id/docs/how-it-works>
- ScreenCaptureKit + VideoToolbox recorder:
  <https://github.com/penguinpecker/free-mac-screen-recorder>
- Sending notification requests to APNs:
  <https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns>
- APNs provider authentication tokens:
  <https://developer.apple.com/library/archive/documentation/NetworkingInternet/Conceptual/RemoteNotificationsPG/CommunicatingwithAPNs.html>
- SpeechAnalyzer vs SFSpeechRecognizer:
  <https://www.transcribex.io/models/apple-on-device/>
  and <https://blakecrosley.com/blog/speech-framework-vs-sfspeechrecognizer>
- SpeechAnalyzer iOS 26 Swift guide:
  <https://swiftcrafted.dev/article/speechanalyzer-speechtranscriber-ios-26-swift>
- Speech skill (SpeechAnalyzer, SFSpeechRecognizer, AVSpeechSynthesizer):
  <https://github.com/ichintansoni/skills-master/blob/HEAD/plugins/skills-master-apple-code/skills/speech/SKILL.md>
- Speech synthesis, SSML, Personal Voice:
  <https://wwdc-quick-look.swiftgg.team/en/articles/wwdc2023-10033/>
- Push-to-talk vs wake word:
  <https://codenamejo.com/blog/push-to-talk-vs-wake-word-activation-hands-free-mobile-2026>
- iOS speech recognition landscape:
  <https://picovoice.ai/blog/ios-speech-recognition/>
- iOS background audio constraints:
  <https://www.signaltrace.wiki/voice-activated-help/TechnicalConstraints/iOS-Background-Audio-Constraints>

## 8. Verification limits

- No Mac or iPhone hardware was available in this environment;
  no Tailscale settings were changed; no code was written.
  Latency, bandwidth, and battery figures are cited from the
  sources above, not measured by Max.
- The next verification step, once a Mac and iPhone are paired
  on a tailnet, is a spike: one WebSocket echo, one 720p WebRTC
  stream over a direct path and over DERP, one APNs round trip,
  and one push-to-talk dictation turn — measuring glass-to-glass
  latency and battery drain for each, before any of this becomes
  product code.
