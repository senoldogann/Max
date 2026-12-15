# Device proof for loosening permissions

Status: built. The engine issues challenges and verifies proofs (`store/device_proof.py`, `store/policy.py`, and the conversation and schedule stores, behind `api/policy.py`, `api/conversations.py`, `api/goals.py`, `api/devices.py` and `api/pairing.py`), and MaxKit creates the key and signs (`Pairing/DeviceProof.swift`, `DeviceProofKeyStore.swift`, `DeviceProofFlow.swift`). It implements `docs/permissions.md`, section "Editing permissions", and the wire shape in t3 decision 1040 (GET /v1/policy, PATCH /v1/policy/categories/{id}), on top of the policy store and read/tighten API. Two independent reviewers (security, platform) approved the design with changes; their verified findings are folded in.

Loosening means: a policy choice that makes any mode less strict, enabling Full Auto on an existing chat, a schedule change from Ask Risky to Full Auto, creating a schedule in Full Auto, or editing the content of a schedule that is or becomes Full Auto. Allowing an approval needs the same proof from a device with an enrolled proof key, and once any device has a key a paired device without one cannot allow at all (section 4). Tightening never needs proof. A paired bearer token alone never suffices to loosen policy.

## 1. Keys

One P-256 signing key per device, created once at enrollment in the Secure Enclave with `SecureEnclave.P256.Signing.PrivateKey(compactRepresentable:accessControl:authenticationContext:)`. The private key never leaves the enclave and cannot be exported. Before creating, check `SecureEnclave.isAvailable` and `LAContext.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics)`: a Mac with an enclave but no biometric sensor (for example an Intel T2 mini) cannot create a `.biometryCurrentSet` key. Access control is `SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly, [.biometryCurrentSet, .privateKeyUsage], nil)`. `.biometryCurrentSet` invalidates the key when a face or finger is added or removed; `.privateKeyUsage` restricts the key to signing (the combination is documented under `SecAccessControlCreateFlags`; the Apple document on protecting keys with the Secure Enclave shows `.privateKeyUsage` alone). Persist `privateKey.dataRepresentation` — an enclave-encrypted blob — as binary Data in the Keychain (section 7); per signature, load it with `init(dataRepresentation:authenticationContext:)`, passing the same `LAContext` instance that was just evaluated, then sign immediately.

Signing happens through the `LAContext` the user just authenticated with. The prompt is `LAContext.evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, localizedReason:)`. Apple Developer Documentation, "Logging a User into Your App with Face ID or Touch ID". There is no passcode fallback: `.deviceOwnerAuthentication` is never used here, so a passcode alone cannot loosen policy; the LA fallback button returns `userFallback`, which the app treats as a cancel and never turns into an app passcode path. Signatures are ECDSA P-256 with SHA-256 (CryptoKit hashes internally); the signature is the DER encoding and the public key is `derRepresentation` (SPKI), both base64url without padding everywhere, decoded strictly. Python verifies with `cryptography`'s `verify(sig, data, ECDSA(SHA256()))`, which takes the DER signature directly. The public key is sent to maxd when enrolling the device (section 2) and is stored per device. A device without a Secure Enclave (Simulator, old hardware) has no key and cannot loosen anything.

Mac: the same code path on Apple silicon Macs and on Touch ID Macs. "No Touch ID" means no paired biometric sensor: a Magic Keyboard with Touch ID works on a mini or Studio, and Apple Watch unlock does not satisfy biometrics, so it cannot loosen. Do not hard-reject a closed lid; rely on `canEvaluatePolicy` — when it is false there is no loosening from that Mac at all, and the app shows "Touch ID is not available on this Mac" / "Bu Mac'te Touch ID yok" and offers nothing else. Prompts come only from the foreground app on a user action. The Mac (kind `local`) enrolls its key at launch (`enrollMacProofKey`, called from `apps/mac/MacConnection.swift`), through the local-owner flow: the local token file on the Mac's disk is already the owner trust root, so no QR is needed for the Mac itself. That file (`<data_dir>/local-device-token`, 0600 in the 0700 data dir, `engine/src/maxd/store/local_token.py`) is readable by any process running as the owner — but so is the database next to it, so a process that could steal the Mac's proof key through local-owner enrollment could already read the whole policy store today. Mac enrollment through the local-owner flow is therefore no weaker than the status quo.

## 2. Enrollment

The public key reaches maxd only inside the existing owner pairing flow: `ExchangeBody` (`api/pairing.py`) takes an optional `proof_public_key` next to `code` and `device_name`, and the pending row holds it until the owner decides. New device: the phone creates its proof key first, then sends the public key (DER SubjectPublicKeyInfo, base64url without padding) as an extra field of POST /v1/pairing/exchange. The exchange returns a pending device; the owner approves it on the Mac (POST /v1/pairing/pending/{id}/decision). maxd stores the public key on the pending device row at exchange, and the device can sign with it only once the owner allows the pairing; a denied or expired pairing clears it. The owner sees it on the pending prompt: pending offers, the pairing events stream, and the device list all carry `proof_key`, true when the device enrolled a proof key, so the owner knows before approving whether that device will later be able to loosen permissions; the key itself is never sent.

Existing paired devices enroll later without a weaker path: the owner removes the device (DELETE /v1/devices/{id}) and pairs it again; the new pairing carries the public key. A bearer-only enrollment endpoint is explicitly rejected: a stolen bearer could enroll an attacker's key.

The Mac itself enrolls without pairing, through the local-owner flow: PUT /v1/devices/self/proof-key takes `{proof_public_key}` and writes it only to the calling local device's row. The route requires the local device (`require_local_device` in `api/auth.py`): a paired device gets 403 before any write, so the rejected bearer-only endpoint stays rejected for every remote caller. The local bearer is different, because the local token file on the Mac's disk is already the owner trust root (section 1). The key passes the same strict P-256 SPKI check as the pairing exchange; a bad key is 422 and stores nothing. Re-enrollment replaces the key, so a biometric change that invalidates the old key is recovered by enrolling the new one; the enrollment is logged at info level with only the device id. A successful enrollment answers 200 `{"ok": true}`.

The Mac reconfirms enrollment in the background on connection and before a protected action. It sends the current
public key only through its configured loopback endpoint and after identifying exactly one current local row. A failed
or ambiguous receipt does not delete the local key. Before showing Touch ID, Max checks that the same authenticated
row still has a proof key. A second prompt after proof refusal also requires that check; a rejected token stops the
action. For an explicit Allow or secret save, a Mac that has a local proof key does not first try a bearer-only write,
even when the daemon has just renewed its local identity. Paired iPhone behavior is unchanged.

Re-enrollment after a biometric change: `.biometryCurrentSet` invalidates the key, so the device cannot sign.
Once Max confirms the key is invalid, the Mac recreates and enrolls it through the local-owner route. The iPhone
must be removed and paired again. Reinstall, restore, or migration to new hardware may also leave a device key
unusable (`ThisDeviceOnly`, like the pairing token). Signing needs an unlocked device. On re-pair maxd creates
a new device row; the old row stays revoked.

Device removal revokes the key: DELETE /v1/devices/{id} sets `revoked_at` and clears the stored public key in the same transaction; the old row is kept, revoked. A removed device's bearer is already dead (401); its proof key dies with it. Re-pairing after removal creates a new device row with a fresh key. Rotating the local token (`replace_local_token`) and retiring other local rows (`revoke_other_locals`) clear the key the same way, so a rotated local identity never keeps the old key.

## 3. Challenge

POST /v1/policy/challenges (device-authenticated) returns 201 `{challenge_id, nonce, expires_at}`. `nonce` is 32 random bytes, base64url. TTL is 120 seconds. A challenge is single use, bound to the device that requested it, and stored with `consumed_at` NULL until used. Issuing a challenge first deletes the device's expired or consumed rows, and a device holds at most five pending challenges: the sixth ask answers 429 `too_many_challenges` in the `{detail: {code, error}}` shape and writes nothing.

The loosening PATCH carries proof in its body next to the change: `{choice, proof: {challenge_id, signature}}` for policy, and the same `proof` object next to `approval_mode` for the other two routes. The client sends only the new value and `{challenge_id, signature}`; any extra field is 422. maxd derives the target, the old value, the revision and the purpose from the route and its own stored state, builds the canonical bytes below from that state, and verifies the signature over exactly those bytes. The signature is over canonical bytes, UTF-8, LF-separated, trailing LF, no other whitespace:

```
device-proof/v1
{device_id}
{target}
{old}
{new}
{revision}
{purpose}
{nonce}
```

- `device_id`: the integer device id, decimal (`devices.id INTEGER PRIMARY KEY` in `store/migrations.py`; `Device.id: int` in `store/tokens.py`).
- `target`: `policy:{category}` | `conversation:{id}` | `schedule:{id}` | `schedule:new:<sha256 of the canonical spec>` | `schedule:{id}:<sha256 of the canonical edit spec>` (section 4) | `approval:{id}`. A hook secret rotation on a Full Auto schedule signs `schedule:{id}`.
- `old`, `new`: the choice strings (`inherit`/`allow`/`ask`/`block`) for policy; the approval mode (`ask_risky`/`full_auto`) for the mode routes; `none` to `full_auto` for a schedule create; `none` to `hook_secret` for a hook secret rotation; `pending` to `allowed` for approving.
- `revision`: the policy revision, decimal, for purpose `policy`; the literal `none` otherwise.
- `purpose`: `policy` | `conversation_mode` | `schedule_mode` | `schedule_create` | `schedule_edit` | `hook_secret` | `approval_decision`.
- `nonce`: the base64url nonce from the challenge, exactly as issued.

maxd verifies, in order: the challenge exists, belongs to the calling device, is not expired and not consumed; the device is neither revoked nor still pending; the stored public key is a canonical P-256 key and the signature verifies against it over exactly these bytes; the `old` value still matches the stored value. The clock for the expiry check and `consumed_at` is read inside the BEGIN IMMEDIATE transaction, never from the caller. Then it consumes the challenge (sets `consumed_at`) and applies the write in the same BEGIN IMMEDIATE transaction as the revision bump. Any failure writes nothing. A missing or invalid proof answers 403 `needs_device_proof` with the error body shape from decision 1040 (`{detail: {code, error}}`). Unknown, expired, consumed and wrong-device challenges all share that one code; the detailed reason goes only to a structured log, never to the client. On 403 the app fetches a new challenge once and prompts again.

## 4. Other loosenings that need the same proof

| Change | Route today | Proof purpose |
| --- | --- | --- |
| Existing chat Ask Risky to Full Auto | PATCH /v1/conversations/{id}, `approval_mode` (`engine/src/maxd/api/conversations.py`; `ApprovalMode` in `engine/src/maxd/schedules/models.py:24`) | `conversation_mode` |
| Schedule Ask Risky to Full Auto | PATCH /v1/schedules/{id}, `approval_mode` (`engine/src/maxd/api/goals.py`, `SchedulePatch` in `engine/src/maxd/schedules/models.py`) | `schedule_mode` |
| Schedule created in Full Auto | POST /v1/schedules, `approval_mode` (`engine/src/maxd/api/goals.py`, `ScheduleCreate` in `engine/src/maxd/schedules/models.py`) | `schedule_create` |
| Content edit to a Full Auto schedule | PATCH /v1/schedules/{id}, `prompt`/`kind`/`cron`/`run_at`/`timezone` (`engine/src/maxd/store/schedule_proof.py`) | `schedule_edit` |
| Hook secret rotation on a Full Auto schedule | POST /v1/schedules/{id}/hook-secret, optional `{proof}` body (`engine/src/maxd/store/hook_proof.py`) | `hook_secret` |
| Approving, device has a proof key | POST /v1/approvals/{id}/decision with `allow: true` (`engine/src/maxd/api/approvals.py`, `engine/src/maxd/store/approvals.py`) | `approval_decision` |
| Approving from a paired device with no key, while any device has a key | the same route | refused: 403 `needs_device_key` |

New chats default to Full Auto, so creating one needs no proof: that is the owner's standing decision. A new schedule defaults to Ask Risky, so one created in Full Auto is born loosened and needs proof like the switch does: old `none`, new `full_auto`, purpose `schedule_create`. The target binds the content, not just the mode, so a signature captured for one schedule cannot create a different one before its challenge is consumed: `schedule:new:<sha256 of the canonical spec>`, where the canonical spec is the prompt, the cron (null for a one-off), the timezone and the approval mode as sorted-key JSON with no spaces, UTF-8, with JSON escapes only for the quote, the backslash and control characters (lowercase `\u00xx`), the prompt trimmed of Unicode White_Space (exactly what the engine strips before storing, so U+001C..U+001F stay) and the cron's whitespace collapsed as stored. One pure function builds it on each side (`schedule_create_canonical_spec` in `engine/src/maxd/schedules/models.py`, `scheduleCreateCanonicalSpec` in MaxKit), pinned by one shared test vector. The timezone is the stored one, so a client that wants the proof to verify states its timezone instead of leaving the server to fill it. A device with no proof key cannot create a Full Auto schedule. Changing a mode from Full Auto to Ask Risky is tightening and needs no proof. One challenge cannot loosen two things: the signature binds the exact target, diff, revision and purpose.

Editing is the same hole one step later (task 278): without it, a bearer could PATCH the prompt, cron or run_at of a schedule created in Full Auto and the proof bound at creation would mean nothing. So a content edit — prompt, kind, cron, run_at or timezone, judged on the merged spec against the stored row — to a schedule that is or becomes Full Auto needs a fresh proof over the new spec, exactly like create: target `schedule:{id}:<sha256 of the canonical edit spec>`, old the stored mode, new `full_auto`, purpose `schedule_edit`. The canonical edit spec is the create spec plus the kind and the one-off time as whole epoch seconds (`schedule_edit_canonical_spec` in `engine/src/maxd/schedules/models.py`, `scheduleEditCanonicalSpec` in MaxKit, one shared test vector), so a signature for one edit cannot move the schedule to another time or another schedule before its challenge is consumed. A loosening that also edits content signs the edit spec instead of the bare mode switch and carries nothing beyond the edit and the mode; the mode-only switch keeps `schedule_mode`. Edits that only disable a schedule, or that lower it to Ask Risky (content edit included), need no proof, and the mode is never silently downgraded: the UI must never show Full Auto while the engine runs Ask Risky, so a refused or cancelled edit proof leaves the schedule exactly as it was. Goal, provider, desktop and enabled changes are not content and need no proof on their own; resuming a disabled Full Auto schedule therefore stays proof-free, because what runs is still the content a proof bound. MaxKit's schedule session signs the merged spec for both apps' edit flows; there is no separate edit sheet yet, so the session's `update` is the flow an edit sheet will call.

A hook secret arms a remote trigger that lives in third-party systems (CI secrets, Shortcuts), so on a Full Auto schedule rotating it is a loosening too (review-511-r1): target `schedule:{id}`, old `none`, new `hook_secret`, purpose `hook_secret`. The proof binds the schedule id only; the challenge is single-use and short-lived. An Ask Risky schedule rotates by bearer; a proof sent with it is still verified and consumed (a bad one answers 403), so it cannot stay valid and arm the hook after a later switch (review-511-r2). That switch to Full Auto needs its own proof as above and deletes the hook secret: a secret armed without proof never survives it, and the owner re-arms the hook with a `hook_secret` proof. Hook runs themselves run at Ask Risky whatever the schedule's mode, in a chat tainted from its first step (`docs/architecture/engine-api/hooks.md`, signed hooks). No app calls the rotation yet; MaxKit signs it when hook setup ships in the apps.

Approving is the other bearer-only hole: a stolen credential could allow a pending approval. So only `allow: true` needs proof: an allow from a device with an enrolled proof key needs a proof over target `approval:{id}`, old `pending`, new `allowed`. An allow that also creates an "Always allow this site" rule (task 246) is a loosening: new is `allowed+site_rule:{scheme}://{host}` for the exact rule, proof is always required, and a keyless device cannot create one. Denying tightens, and tightening never needs proof, so a deny by bearer alone is fine and any proof sent with it is ignored, never consumed.

Once any active device (not revoked, not pending) has a registered proof key, every allow needs a valid proof from a registered key. A paired device without a key can still deny, but its allow answers 403 `needs_device_key` (`{detail: {code, error}}`) and decides nothing; the app shows "To approve from this device, remove it on your Mac and pair it again with Face ID or Touch ID on." / "Bu cihazdan onaylamak için onu Mac’inden kaldırıp Face ID veya Touch ID açıkken yeniden eşle." and sends no proof prompt. Otherwise a stolen bearer from a keyless phone would allow by itself while the owner's other devices are protected. The local device is the exception: the Mac app's local token allows by bearer when the Mac has no key (a Mac without Touch ID), because that token can enroll a key at will through PUT /v1/devices/self/proof-key (section 2), so refusing it would add no protection; a Mac with a key proves like any device. When no device has a key the rule is off and every keyless device allows by bearer, as before. Removing the last keyed device turns the rule off again, since revoking clears its key. Creating a Full Auto schedule needs proof unconditionally, as before, so a keyless device cannot create one. Either way the row records `decided_by_device` and `decided_credential_kind` (`device_proof` or `bearer`), so a bearer-only decision is visible in the approvals store and on the wire.

## 5. Failure table

| Failure | HTTP | Code | App text (en / tr) |
| --- | --- | --- | --- |
| Cancelled | — (no request sent) | local | Biometric check cancelled. Nothing changed. / Biyometrik doğrulama iptal edildi. Hiçbir şey değişmedi. |
| Biometry lockout | — (no request sent) | local | Too many failed attempts. Try again later. / Çok fazla başarısız deneme. Daha sonra yeniden deneyin. |
| Biometrics not enrolled | — (no request sent) | local | No Face ID or Touch ID is set up. Set it up to use biometric approval. / Face ID veya Touch ID ayarlı değil. Biyometrik onay için ayarlayın. |
| Biometrics not available | — (no request sent) | local | Biometric approval is not available on this device. / Bu cihazda biyometrik onay kullanılamıyor. |
| Unenrolled | 403 | `needs_device_proof` | This device has no biometric approval key. Remove this device on your Mac and pair it again. / Bu cihazda biyometrik onay anahtarı yok. Bu cihazı Mac'inizden kaldırıp yeniden eşleyin. |
| Keyless device allows while another device has a key | 403 | `needs_device_key` | To approve from this device, remove it on your Mac and pair it again with Face ID or Touch ID on. / Bu cihazdan onaylamak için onu Mac’inden kaldırıp Face ID veya Touch ID açıkken yeniden eşle. |
| Biometric changed | — (local key invalid, no request sent) | local | Your Face ID or Touch ID changed. Set up biometric approval again. / Face ID veya Touch ID ayarınız değişti. Biyometrik onayı yeniden kurun. |
| Revoked device | 401 | existing device-auth error | This device was removed. Pair it again to continue. / Bu cihaz kaldırıldı. Devam etmek için yeniden eşleyin. |
| Challenge invalid | 403 | `needs_device_proof` | This approval is unknown, expired, already used, or from another device. Start again. / Bu onay bilinmiyor, süresi doldu, zaten kullanıldı veya başka bir cihazdan geldi. Yeniden başlayın. |
| Revision race | 412 | `stale_revision` | Permissions changed just now. Review the current settings and try again. / İzinler az önce değişti. Güncel ayarları inceleyip yeniden deneyin. |

There is no separate expired-challenge code: unknown, expired, consumed and wrong-device challenges all answer 403 `needs_device_proof`, and the detailed reason goes only to a structured log. The 401 for a revoked device is the existing device-auth failure (`missing or invalid device token`); the policy error object does not apply because auth runs before the route.

## 6. Threats

- Stolen bearer token: a stolen device token still lets the thief act as the device (existing risk, unchanged), but it cannot loosen policy, nor allow an approval once any device has a key: both need a signature from the Secure Enclave key, which never leaves the device and needs a fresh biometric.
- Mac local-owner enrollment: any process running as the owner can read the local token and enroll its own key. The same process can already write `maxd.sqlite3` and `MEMORY.md` directly (the data dir is 0700, owner-only), so same-user malware is out of scope, like a compromised maxd. Device proof protects remote devices and stolen bearers, not the owner's own account.
- Malicious paired device: a paired device is a device the owner chose to trust. If its OS is compromised, the attacker can misuse that device's own key, but only for that device's policy changes, and only with a fresh biometric on that device. The owner can undo any change by tightening from the Mac (no proof needed) and can revoke the device, which kills its key.
- Replay: the signature binds a single-use nonce, the exact diff, the revision and the purpose. A captured signature fails on reuse because the challenge is consumed, and fails on a different diff because the signed bytes differ.
- Compromised maxd process: out of scope. maxd holds the policy store, the device table and the public keys; a compromised process can rewrite policy directly, so no client-side proof can help. This design protects the path between an honest device and an honest maxd; it does not protect maxd from itself.

What this design does not protect against: a coerced owner (biometrics authenticate presence, not intent or freedom from duress); a device whose biometric enrollment is not the owner's (a face or finger the owner did not enroll is trusted as the owner); the owner loosening by mistake (tightening afterwards is always available without proof); and anything outside the loosening path — it does not make the bearer token, the pairing code, or the local token file safer than they already are.

## 7. Where it lives

Engine (`engine/src/maxd/`):

- `api/pairing.py`: `ExchangeBody` carries an optional `proof_public_key` (DER SPKI, base64url without padding); `register_exchange` passes it to `Pairing.exchange`; revoking a device also clears the proof key.
- `pairing/state.py`: `Pairing.exchange` holds the key on the pending row; `decide(allow=True)` keeps it; deny and expiry discard it.
- `store/tokens.py`: the `devices` table has `proof_public_key`; `DeviceTokenStore.revoke` clears it.
- `store/migrations.py`: one migration adds the column above plus a `policy_challenges` table (`challenge_id`, `device_id`, `nonce`, `expires_at`, `consumed_at`).
- `api/policy.py` and `store/policy.py`: POST /v1/policy/challenges; PATCH /v1/policy/categories/{id} takes the `proof` field and runs the verify-and-consume step in the same transaction as the revision bump.
- `api/conversations.py`: `update_conversation` requires proof when `approval_mode` goes `ask_risky` to `full_auto`.
- `api/goals.py`: `update_schedule` requires proof when `approval_mode` goes `ask_risky` to `full_auto` or a content edit lands on a Full Auto schedule, and `create_schedule` requires it for a schedule created in `full_auto`. Which proof a patch needs is decided in `store/schedule_proof.py`.
- `api/hook_provisioning.py` and `store/hook_proof.py`: rotating the hook secret of a Full Auto schedule requires a `hook_secret` proof over `schedule:{id}`; an Ask Risky schedule rotates by bearer, and a proof sent with it is verified and consumed. `api/hook_provisioning.py`: switching a schedule to Full Auto deletes its hook secret first.
- `api/approvals.py`, `store/approvals.py` and `store/approval_credential.py`: an allow from a device with a proof key requires proof, an allow from a keyless paired device while any device has a key is refused with `needs_device_key`, a deny never needs proof; the row records `decided_credential_kind` beside `decided_by_device`.
- `api/devices.py`: `PUT /v1/devices/self/proof-key` enrolls the Mac's key, local device only (`require_local_device`), through `set_proof_key` in `store/tokens.py`.
- `store/device_proof.py`: the shared `DeviceProof` carrier and `verify_and_consume_proof`, used by the policy, conversation and schedule loosening paths; `canonical_proof_bytes` builds the signed bytes for any purpose.

MaxKit (`apps/MaxKit/Sources/MaxKit/`):

- `Pairing/DeviceProof.swift`: the pure parts: canonical bytes, base64url and failure mapping.
- `Pairing/DeviceProofKeyStore.swift`: creates the Secure Enclave key, prompts with `LAContext`, signs, and keeps a Keychain item holding the proof key's `dataRepresentation` as binary Data (generic password, `ThisDeviceOnly`; on macOS with `kSecUseDataProtectionKeychain` true). The private key itself stays in the enclave; only the enclave-encrypted blob is stored.
- `Pairing/DeviceProofFlow.swift`: the challenge, prompt and sign sequence the chat, schedule and permission screens use, and the Mac's launch-time enrollment.
- `Pairing/PairingLink.swift`: the exchange sends `proof_public_key`.
- `API/MaxClient+PolicyProof.swift`: `createPolicyChallenge`, `enrollProofKey` and the schedule mode call; the policy (`MaxClient+Policy.swift`), conversation mode, schedule create and approval decision (`MaxClient.swift`) calls carry the same optional `proof`. The approval sessions and the notification Allow actions (`apps/mac/ApprovalNotifier.swift`, `apps/ios/Push/PushRegistrar.swift`, both bringing Max to the foreground) send no proof first and sign only when maxd answers 403 `needs_device_proof`, so a deny or a device with no key never prompts; a 403 `needs_device_key` becomes `DeviceProofFailure.needsDeviceKey` and shows the Settings hint (`DeviceProofFlow.deciding`); a failed or cancelled proof from a notification, or that refusal, leaves the approval pending and opens Approvals.
- `apps/project.yml`: `INFOPLIST_KEY_NSFaceIDUsageDescription` on the MaxIOS target (Face ID prompt; the app crashes without it on Face ID devices). macOS needs none.

Open questions: none.

## Planned Initiative opt-in

[Task 242](initiative.md#device-wire-contract) would extend the canonical target and
purpose lists in section 3 and the route/purpose table in section 4 with
`initiative:enabled` / `initiative_enable`. Its canonical old and new values are
`off` and `on`; its signed revision is the current Initiative generation. The
existing `policy_challenges` table needs no new columns or purpose rows. Store and
consume the challenge under the current device as today; the consumed challenge and
new `initiative_state.enabled/generation/updated_at` are written together. Verify
revocation, expiry, one-time use, revision and canonical bytes before either write.
This never writes `permission_policy`. Off, a no-op, and cancel require only the
existing device authentication. Missing or invalid proof leaves Initiative off.

Extend MaxKit's `Pairing/DeviceProof.swift` purpose and canonical-byte cases, and
wire `DeviceProofFlow` from the Mac and iPhone General switch through the same
challenge and foreground biometric signing. The app supplies `enabled`, generation
and the existing proof object, never its own target or purpose. Stale generation
refetches status; no fallback to a weaker credential. Add cross-language canonical
bytes tests and tests for another purpose/device, stale generation and replay.
None of these contract additions is live until Task 242 ships.
