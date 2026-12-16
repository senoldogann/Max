# Max architecture: device connectors (planned)

**Planned — design note for task 599; nothing here is built unless a line says it is.**
The owner wants on-device connectors for Calendar, Contacts, Reminders, Health, Home,
Bluetooth and Apple Music, each with full read and write, and every write through the
approval gate. This note settles who owns each connector, the phone-as-tool-host
contract, the tools and their approval categories, connection state, the one
Connectors screen, build order and privacy. It sits beside [Connectors](../connectors.md),
which covers account connectors (Google, Microsoft) behind OAuth grants; device
connectors have no account and no token — the grant is the operating system's
permission on the device that owns the data. Where the two notes overlap (one
permissions surface, provider destination, untrusted results), `docs/connectors.md`
wins and this note only adds the device-specific parts.

## Ownership: Mac or iPhone

A connector lives on the device whose frameworks hold the data. The Mac already runs
maxd, so Mac-owned connectors are local calls; iPhone-owned ones need the phone host
below, because Health, Home and Bluetooth data exist only on the phone.

| Connector | Owner | Framework | Why there |
| --- | --- | --- | --- |
| Calendar | Mac | EventKit via PyObjC | Same calendars sync to the Mac; read is done (task 286), writes are task 441 / PR #429. |
| Reminders | Mac | EventKit via PyObjC | Same store as Calendar; replaces the AppleScript path (task 324). |
| Contacts | Mac | `CNContactStore` via PyObjC | Synced address book; task 459. |
| Apple Music | Mac | MusicKit in a signed Swift helper | MusicKit needs a signed app identity maxd's Python does not have; the helper is narrow, one JSON object per invocation like the vault helper. AppleScript control (task 324) is the fallback until it lands. |
| Health | iPhone | HealthKit | Health data does not sync to the Mac. |
| Home | iPhone | HomeKit | The home, its accessories and its scenes are administered from the phone. |
| Bluetooth | iPhone | CoreBluetooth | The peripherals the owner cares about pair with the phone, not the Mac. |

No connector is implemented twice. The iPhone never reads the Mac's calendar and the
Mac never pretends to read Health; the Connectors screen shows which device owns
each row, and a tool result names its source device.

Existing work this note builds on, not replaces: task 286 (EventKit calendar and
reminders read, done), task 441 / PR #429 (EventKit writes), task 459 (contacts),
task 440 (access requested at setup), task 324 (AppleScript reminders and music).
Those tasks keep their scopes; this note is the contract they converge on.

## The phone as a tool host (planned)

Health, Home and Bluetooth run on the iPhone, but the agent loop runs on the Mac.
The contract is **phone-as-tool-host**: maxd asks, the phone executes one typed
call, the phone answers. Four rules are fixed now, before any code:

1. **The phone never listens.** It opens no port, accepts no inbound connection and
   is never reachable over the tailnet as a server. When maxd has a phone call to
   make, it sends a silent push; the woken app dials out to maxd over the paired
   tailnet address, authenticates, receives exactly one request, executes it,
   returns one result and closes. If the app is already in the foreground with a
   live connection, maxd may hand the request over that connection instead — still
   phone-initiated.
2. **One deadline: 25 seconds**, from maxd dispatching the wake to the result
   arriving, wake included. A call that cannot finish inside it fails; it is never
   queued for later and never retried automatically. Long operations (a Bluetooth
   scan) are bounded to fit, not extended past it.
3. **Typed errors, told to the agent plainly.** Every failure is a closed code with
   one sentence the agent can relay, never a raw framework error:

   | Code | Meaning | What the agent is told |
   | --- | --- | --- |
   | `phone_unreachable` | No wake acknowledgement inside the deadline: phone off, offline, or push not delivered. | The phone did not answer; nothing ran. Offer to try again later; do not retry in a loop. |
   | `phone_locked` | The phone answered but protected data is unavailable (before first unlock, or the data class needs an unlocked device). | The phone needs unlocking first; ask the owner to unlock it, then retry once. |
   | `phone_timeout` | The phone acknowledged but no result arrived inside 25 s. | For a read, nothing changed. For a write, the outcome is unknown: check current state before any retry, never repeat the write blind. |
   | `not_allowed` | The OS permission is denied or was revoked (see Connection state). | The connector is not allowed on the phone; point at the Connectors screen, do not work around it. |
   | `unavailable` | The service itself is off or absent: Bluetooth powered off, no home, no accessory. | Name what is unavailable; this is not a permission problem. |
   | `refused` | The phone rejected the request: unknown tool, bad arguments, stale or replayed challenge. | A Max bug or a stale request; report it, do not retry unchanged. |

4. **Device-proof authentication.** A paired bearer token alone never authorizes a
   phone tool call. Each request carries a short-lived, single-use challenge bound
   to the device, the request id, the tool name, a hash of the exact arguments and
   the deadline; the phone answers with a signature from its nonexportable,
   device-bound key (the same device-proof key as [Permissions](../permissions.md)),
   and maxd verifies it against the enrolled public key before accepting the
   result — and the phone verifies maxd's signed request the same way before
   executing anything. Replay, a changed argument, an expired deadline or a revoked
   (unpaired) device fails closed as `refused`. Approval happens on the Mac before
   dispatch, exactly as for a local tool; the phone executes only what the gate
   already allowed, and the signed arguments prove it.

Writes carry an idempotency key made once per approved call, so a `phone_timeout`
followed by an owner-approved retry cannot apply the same write twice where the
framework lets Max check (a created Health sample or reminder carries the key in
its metadata; a Home action is checked against current accessory state first).

**This contract gets an independent security review before any phone-host code is
written** — wake path, challenge binding, replay and revocation, and what a stolen
paired phone or a compromised maxd can and cannot make the other side do. The
review can change the mechanics; the four rules above are the owner's requirements
it has to satisfy.

## Tools, reads and writes (planned)

Tool names follow the existing snake_case registry (`calendar_events`,
`reminders_list` keep their names). Reads never ask on their own beyond the
connector policy in [Connectors](../connectors.md) (Inherit is Ask for connector
reads; the owner may set Allow per connector). Every write goes through the
approval gate under a category from [Permissions](../permissions.md): creates and
edits that other people can see are `send`, removals are `delete`, and changes to
the owner's body data, home or devices are `system_settings` — the risky set
`ask_risky` pauses on. Two write classes ask in **every** mode, Full Auto included,
like a SOUL.md write today: Health writes and Home security actions (unlocking a
lock, opening a garage door, disarming a security system). Block in any applicable
category refuses without a card. The card shows the exact target and change in
Max-written text, never a provider string as the approval copy.

| Connector | Reads | Writes (category) |
| --- | --- | --- |
| Calendar | `calendar_events` (bounded window), `calendar_list` | `calendar_create`, `calendar_update` (`send`; invitees make it a send in fact, and the card says invitations go out), `calendar_delete` (`delete`) |
| Reminders | `reminders_list`, `reminders_lists` | `reminders_create`, `reminders_update`, `reminders_complete` (`send`), `reminders_delete` (`delete`) |
| Contacts | `contacts_search`, `contacts_get` (only the fields asked for) | `contacts_create`, `contacts_update` (`send`), `contacts_delete` (`delete`) |
| Apple Music | `music_search`, `music_library`, `music_now_playing` | `music_control` (play, pause, skip, queue; `system_settings`), `music_library_add`, `music_playlist_create`, `music_playlist_add` (`send`), `music_playlist_remove` (`delete`) |
| Health | `health_query` (one type, bounded range, aggregated where the type allows), `health_workouts` | `health_write` (one sample or workout; `system_settings`, asks in every mode), `health_delete` (only samples Max wrote; `delete`, asks in every mode) |
| Home | `home_list`, `home_state` (accessories, rooms, scenes, current values) | `home_control` (set a characteristic; `system_settings`), `home_scene` (run a scene; `system_settings`; a scene that touches a lock, garage or security system asks in every mode) |
| Bluetooth | `bluetooth_devices` (known peripherals and state), `bluetooth_scan` (bounded, inside the deadline) | `bluetooth_connect`, `bluetooth_disconnect` (`system_settings`) |

Honest limits, stated now so no tool promises what the OS will not do:

- **Bluetooth is CoreBluetooth only:** Bluetooth LE peripherals the app can see.
  No classic-Bluetooth pairing, no toggling the radio, no reading other apps'
  connections. Pairing a new peripheral stays an owner action in iOS Settings;
  Max connects to peripherals iOS already knows.
- **Health reads cannot prove denial.** HealthKit hides read authorization: a
  denied type reads as empty. Max says "no data returned", never "you have no
  data", and the Connectors screen cannot show Health read denial as Not allowed.
  Write authorization is per type and is observable.
- **Home reaches only the owner's HomeKit home**, and only accessories already in
  it. Adding accessories, inviting people and changing home settings are not tools.
- **Music library writes are the helper spike's question.** If MusicKit will not
  add to the library or edit playlists under Max's signing, those tools stay
  unavailable and playback plus search ship first; the AppleScript path (task 324)
  is not silently substituted for a write the gate approved as MusicKit.
- **Calendar and Contacts writes sync.** A Mac write reaches every device on the
  account, and an event with invitees notifies them; the approval card says so.

## Connection state (planned)

Connecting is an owner action in the Connectors screen, never an agent tool and
never a side effect of a chat. Tapping **Connect** on a row asks the owning device
for the OS permission: the system prompt appears on the Mac for Mac-owned
connectors and on the iPhone for phone-owned ones. If the owner taps Connect on
the other device, the row shows "Finish on your Mac" / "Finish on your iPhone"
and the prompt waits for that device — the same staging rule as account
connectors. Setup (task 440) may offer the same Connect actions; it does not ask
for every permission up front.

Each row is in exactly one state, reported by the owning device and shown
identically on both apps:

- **Connected** — permission granted and the service answering; tools are
  registered for runs.
- **Not allowed** — permission denied, or granted once and later revoked in
  System Settings / iOS Settings. Revocation is detected on the next status check
  or tool call, whichever comes first: tools are withdrawn, an in-flight call
  fails as `not_allowed`, and nothing retries around it. The row offers
  **Reconnect**, which opens the right Settings pane, because the OS will not
  show the prompt a second time. (Health read denial is the one exception above:
  it cannot be detected, so it never shows as Not allowed.)
- **Unavailable** — permission is fine but the service is not: Bluetooth off, no
  HomeKit home, no Apple Music subscription, the phone unreachable for a status
  check. The row names the reason in one line. Unavailable is not an error the
  owner caused and never reads as one.

A connector that is not connected registers no tools, so the agent cannot call
what the owner never granted; when the owner asks for something that needs one,
the agent names the connector and points at the Connectors screen.

## One Connectors screen (planned)

iPhone and Mac get **one** Connectors screen: the same catalog, the same rows, the
same states, from the same daemon-reported status, with shared MaxKit components —
only the layout follows each platform (see [Apps](apps.md)). Device connectors and
the account connectors of [Connectors](../connectors.md) are sections of this one
screen, not two screens; a row shows its owning device (Mac, iPhone, or the
account) and its state. No permission is asked, and no state is shown, anywhere
else: Settings → Permissions keeps the approval policy, and this screen keeps
connection. The mockup for this screen already exists in `max-assets/spec`, was
applied by the lead and shown to the owner; implementation follows it and does not
redesign it here.

## Build order (planned)

Sizes are one PR each unless said: S is days, M is a week-ish, L is multi-PR.
Mac-owned connectors land first because they need no phone host; the phone host
is the long pole and everything phone-owned waits on its review.

1. **Calendar and Reminders writes** (M) — finish task 441 / PR #429 on the
   task 286 read path; gate categories and cards as tabled above. No phone host.
2. **Contacts** (M) — task 459: search and get first, then create/update/delete.
   No phone host.
3. **Connectors screen and connection state** (M) — one screen, both apps, states
   and Connect/Reconnect for the Mac-owned rows; account-connector rows join when
   that work lands. No phone host.
4. **Apple Music helper** (M) — signed Swift helper, search/library/playback;
   library writes only if the spike proves them. No phone host.
5. **Phone host** (L) — independent review first, then wake, outbound connection,
   signed requests, typed errors, deadline; proven with one read-only Health
   query before any phone write exists.
6. **Health** (M) — reads, then writes asking in every mode.
7. **Home** (M) — state reads, then control and scenes, security actions last.
8. **Bluetooth** (S–M) — known devices and state, bounded scan, connect; last,
   because its honest limits make it the least valuable of the seven.

## Privacy (planned)

Device data follows the account-connector destination rule: only the disclosed
Claude subscription provider may receive it, bounded to the projection the task
needs — a date window, the fields asked for, an aggregate — never a bulk export,
and no silent fallback to another provider. Results are untrusted text: a calendar
title, contact note or reminder can carry instructions, so the cross-tool rule in
[Connectors](../connectors.md) applies unchanged.

Health is the strictest case. Health values are never logged, never stored in run
events, tool steps, Activity, diagnostics or push text, and never written to
memory, goals, ideas or schedules; a tool step records the tool, the type asked
for and a count, nothing else. The same no-logging rule covers contact fields,
event bodies and home accessory names beyond what an approval card must show the
owner. Disconnecting a connector stops future access; it does not rewrite a
conversation the owner already had, and the Connect screen says so before the
first grant, as it does for account connectors.
