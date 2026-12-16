import CryptoKit
import Foundation
import LocalAuthentication

/// Device proof for loosening permissions (`docs/device-proof.md`): one
/// Secure Enclave P-256 key per device, created at pairing, signing the
/// canonical bytes of section 3 after a fresh biometric check. The pure
/// parts (canonical bytes, base64url, failure mapping) are tested without
/// hardware; `DeviceProofKeyStore` in `DeviceProofKeyStore.swift` is
/// the thin Secure Enclave, Keychain and LocalAuthentication adapter.

/// What a proof loosens, as the canonical bytes name it. Conversation
/// and schedule ids are the strings the API uses in the PATCH path, so
/// the signed target names exactly the row the request names.
public enum DeviceProofTarget: Equatable, Sendable {
    case policy(category: String)
    /// Turning Never ask on (task 830): the largest loosening the
    /// policy has, signed `off` to `on` at purpose `policy`. Turning
    /// it off tightens and needs no proof.
    case neverAsk
    case conversation(id: String)
    case schedule(id: String)
    /// A schedule being created in Full Auto: it has no id yet, so the
    /// target binds the canonical spec instead (task 215), and a
    /// signature captured for one schedule cannot create a different
    /// one before its challenge is consumed.
    case newSchedule(prompt: String, cron: String?, timezone: String, approvalMode: String)
    /// A Full Auto schedule being edited (task 278): the id plus the
    /// hash of the merged spec, so a signature captured for one edit
    /// cannot edit another schedule or move this one to other content.
    case editedSchedule(
        id: String, prompt: String, kind: String, cron: String?, runAt: String?,
        timezone: String, approvalMode: String
    )
    case approval(id: String)
    /// Erasing Max: the whole owner data set, named by the same target
    /// (`docs/privacy.md`).
    case erase
    /// A secret card being saved to the vault (task 576): the target
    /// binds the card, never the value, which no signature covers.
    case secretRequest(id: String)

    /// The `target` line of the canonical bytes.
    public var wireValue: String {
        switch self {
        case .policy(let category): return "policy:\(category)"
        case .neverAsk: return "policy:never_ask"
        case .conversation(let id): return "conversation:\(id)"
        case .schedule(let id): return "schedule:\(id)"
        case .newSchedule(let prompt, let cron, let timezone, let approvalMode):
            return scheduleCreateProofTarget(
                prompt: prompt, cron: cron, timezone: timezone, approvalMode: approvalMode
            )
        case .editedSchedule(
            let id, let prompt, let kind, let cron, let runAt, let timezone, let approvalMode
        ):
            return scheduleEditProofTarget(
                id: id, prompt: prompt, kind: kind, cron: cron, runAt: runAt,
                timezone: timezone, approvalMode: approvalMode
            )
        case .approval(let id): return "approval:\(id)"
        case .erase: return "erase"
        case .secretRequest(let id): return "secret_request:\(id)"
        }
    }
}

/// Why a proof is being signed, as the canonical bytes name it.
public enum DeviceProofPurpose: String, Equatable, Sendable {
    case policy
    case conversationMode = "conversation_mode"
    case scheduleMode = "schedule_mode"
    case scheduleCreate = "schedule_create"
    case scheduleEdit = "schedule_edit"
    case approvalDecision = "approval_decision"
    /// A paired device erasing the owner's data (`docs/privacy.md`).
    case erase
    case secretSave = "secret_save"
}

/// The exact bytes a loosening signature covers (section 3): UTF-8,
/// LF-separated, one trailing LF, no other whitespace. `revision` is the
/// policy revision for purpose `policy` and nil otherwise, which writes
/// the literal `none`. `nonce` is the challenge nonce exactly as issued.
public func deviceProofCanonicalBytes(
    deviceID: Int,
    target: DeviceProofTarget,
    old: String,
    new: String,
    revision: Int?,
    purpose: DeviceProofPurpose,
    nonce: String
) -> Data {
    let lines = [
        "device-proof/v1",
        String(deviceID),
        target.wireValue,
        old,
        new,
        revision.map(String.init) ?? "none",
        purpose.rawValue,
        nonce,
    ]
    return Data((lines.joined(separator: "\n") + "\n").utf8)
}

/// The canonical spec a Full Auto create signature binds (task 215):
/// sorted-key JSON with no spaces, UTF-8, of exactly the prompt, the
/// cron (null for a one-off), the timezone and the approval mode. The
/// prompt is trimmed and the cron's whitespace collapsed, matching how
/// the engine stores them. The engine builds the same string in
/// `schedule_create_canonical_spec`; both sides pin one test vector.
public func scheduleCreateCanonicalSpec(
    prompt: String, cron: String?, timezone: String, approvalMode: String
) -> String {
    let trimmedPrompt = prompt.trimmingCharacters(in: scheduleSpecWhitespace)
    let collapsedCron = cron.map { value in
        value.unicodeScalars
            .split(whereSeparator: { scheduleCronWhitespace.contains($0) })
            .map { String($0) }
            .joined(separator: " ")
    }
    let cronJSON = collapsedCron.map(jsonStringLiteral) ?? "null"
    return "{\"approval_mode\":\(jsonStringLiteral(approvalMode)),\"cron\":\(cronJSON),"
        + "\"prompt\":\(jsonStringLiteral(trimmedPrompt)),"
        + "\"timezone\":\(jsonStringLiteral(timezone))}"
}

/// Unicode White_Space, the set the engine trims a prompt with
/// (`SPEC_WHITESPACE` in `engine/src/maxd/schedules/models.py`). Spelled
/// out instead of `.whitespacesAndNewlines` so both sides trim exactly
/// the same scalars and the signed prompt is the one the engine stores.
let scheduleSpecWhitespace = CharacterSet(
    charactersIn: "\t\n\u{0B}\u{0C}\r \u{85}\u{A0}\u{1680}\u{2000}\u{2001}\u{2002}"
        + "\u{2003}\u{2004}\u{2005}\u{2006}\u{2007}\u{2008}\u{2009}\u{200A}\u{2028}"
        + "\u{2029}\u{202F}\u{205F}\u{3000}"
)

/// The scalars the engine collapses in a cron: Python's `str.split()`
/// whitespace, which is White_Space plus U+001C..U+001F.
let scheduleCronWhitespace = scheduleSpecWhitespace.union(
    CharacterSet(charactersIn: "\u{1C}\u{1D}\u{1E}\u{1F}")
)

/// The proof target for creating a schedule: `schedule:new:<sha256>`,
/// the hash over `scheduleCreateCanonicalSpec`. The rest of the signed
/// bytes stay old `none`, new `full_auto`, purpose `schedule_create`.
public func scheduleCreateProofTarget(
    prompt: String, cron: String?, timezone: String, approvalMode: String
) -> String {
    let canonical = scheduleCreateCanonicalSpec(
        prompt: prompt, cron: cron, timezone: timezone, approvalMode: approvalMode
    )
    let hash = SHA256.hash(data: Data(canonical.utf8))
        .map { String(format: "%02x", $0) }.joined()
    return "schedule:new:\(hash)"
}

/// The canonical spec a Full Auto edit signature binds (task 278):
/// like the create spec, plus the kind and the one-off time as whole
/// epoch seconds (null for a cron schedule), so an edit signature
/// binds when it runs too. The engine builds the same string in
/// `schedule_edit_canonical_spec`; both sides pin one test vector.
/// A `runAt` that does not parse signs as null, which no stored
/// one-off matches, so maxd refuses it like the patch itself.
public func scheduleEditCanonicalSpec(
    prompt: String, kind: String, cron: String?, runAt: String?,
    timezone: String, approvalMode: String
) -> String {
    let trimmedPrompt = prompt.trimmingCharacters(in: scheduleSpecWhitespace)
    let collapsedCron = cron.map { value in
        value.unicodeScalars
            .split(whereSeparator: { scheduleCronWhitespace.contains($0) })
            .map { String($0) }
            .joined(separator: " ")
    }
    let cronJSON = collapsedCron.map(jsonStringLiteral) ?? "null"
    let runAtJSON =
        runAt.flatMap(parseISO8601Date)
        .map { String(Int($0.timeIntervalSince1970.rounded(.down))) } ?? "null"
    return "{\"approval_mode\":\(jsonStringLiteral(approvalMode)),\"cron\":\(cronJSON),"
        + "\"kind\":\(jsonStringLiteral(kind)),"
        + "\"prompt\":\(jsonStringLiteral(trimmedPrompt)),\"run_at\":\(runAtJSON),"
        + "\"timezone\":\(jsonStringLiteral(timezone))}"
}

/// The proof target for editing a schedule: `schedule:{id}:<sha256>`,
/// the hash over `scheduleEditCanonicalSpec`. The rest of the signed
/// bytes stay old mode, new `full_auto`, purpose `schedule_edit`.
public func scheduleEditProofTarget(
    id: String, prompt: String, kind: String, cron: String?, runAt: String?,
    timezone: String, approvalMode: String
) -> String {
    let canonical = scheduleEditCanonicalSpec(
        prompt: prompt, kind: kind, cron: cron, runAt: runAt,
        timezone: timezone, approvalMode: approvalMode
    )
    let hash = SHA256.hash(data: Data(canonical.utf8))
        .map { String(format: "%02x", $0) }.joined()
    return "schedule:\(id):\(hash)"
}

/// One JSON string literal, escaped exactly as the engine's
/// `json.dumps(..., ensure_ascii=False)` escapes it: quotes, backslash
/// and the named control escapes, other controls as `\u00xx`, and
/// everything else raw UTF-8.
func jsonStringLiteral(_ value: String) -> String {
    var result = "\""
    for scalar in value.unicodeScalars {
        switch scalar {
        case "\"": result += "\\\""
        case "\\": result += "\\\\"
        case "\n": result += "\\n"
        case "\r": result += "\\r"
        case "\t": result += "\\t"
        case "\u{08}": result += "\\b"
        case "\u{0C}": result += "\\f"
        default:
            if scalar.value < 0x20 {
                result += String(format: "\\u%04x", scalar.value)
            } else {
                result.unicodeScalars.append(scalar)
            }
        }
    }
    return result + "\""
}

/// Base64url without padding, the one encoding every proof value uses:
/// the public key at pairing, the signature in the PATCH.
public func base64URLEncoded(_ data: Data) -> String {
    data.base64EncodedString()
        .replacingOccurrences(of: "+", with: "-")
        .replacingOccurrences(of: "/", with: "_")
        .replacingOccurrences(of: "=", with: "")
}

/// Why a loosening did not happen, one case per row of the section 5
/// failure table. `authenticationFailed` and `deviceLocked` are the
/// local outcomes the table does not name: the prompt returned without
/// a match, and the Keychain item could not be read while locked.
/// `needsDeviceKey` is the engine refusing an allow from a device with
/// no proof key because another of the owner's devices has one.
public enum DeviceProofFailure: Error, Equatable, Sendable {
    case cancelled
    case authenticationFailed
    case lockout
    case notEnrolled
    case notAvailable
    case unenrolled
    case biometricChanged
    case revoked
    case challengeInvalid
    case staleRevision
    case deviceLocked
    case needsDeviceKey
}

/// The failure one `LAError` code means. `userFallback` is a cancel:
/// there is no passcode path behind it, by design.
public func deviceProofFailure(for code: LAError.Code) -> DeviceProofFailure {
    switch code {
    case .userCancel, .userFallback, .systemCancel, .appCancel:
        return .cancelled
    case .authenticationFailed:
        return .authenticationFailed
    case .biometryLockout:
        return .lockout
    case .biometryNotEnrolled:
        return .notEnrolled
    case .biometryNotAvailable, .passcodeNotSet, .invalidContext, .notInteractive:
        return .notAvailable
    default:
        return .notAvailable
    }
}

/// The failure one engine refusal means, or nil when the answer is not a
/// proof refusal the table names. A 403 `needs_device_proof` covers both
/// the unenrolled row and the challenge-invalid row, and the engine
/// deliberately does not say which; the client knows whether it holds a
/// key, so `hasLocalKey` picks the row. A 403 `needs_device_key` is an
/// allow from this keyless device while another device has a key.
public func deviceProofFailure(
    statusCode: Int, code: String?, hasLocalKey: Bool
) -> DeviceProofFailure? {
    switch (statusCode, code) {
    case (403, "needs_device_proof"):
        return hasLocalKey ? .challengeInvalid : .unenrolled
    case (403, "needs_device_key"):
        return .needsDeviceKey
    case (412, "stale_revision"):
        return .staleRevision
    default:
        return nil
    }
}

/// The owner's words for one failure, en and tr, exactly as the section 5
/// table words them.
public func deviceProofFailureText(
    _ failure: DeviceProofFailure, locale: Locale
) -> String {
    let key: String.LocalizationValue
    switch failure {
    case .cancelled:
        key = "Biometric check cancelled. Nothing changed."
    case .authenticationFailed:
        key = "Biometric check failed. Nothing changed."
    case .lockout:
        key = "Too many failed attempts. Try again later."
    case .notEnrolled:
        key = "No Face ID or Touch ID is set up. Set it up to use biometric approval."
    case .notAvailable:
        key = "Biometric approval is not available on this device."
    case .unenrolled:
        key =
            "This device has no biometric approval key. Remove this device on your Mac and pair it again."
    case .biometricChanged:
        key = "Your Face ID or Touch ID changed. Set up biometric approval again."
    case .revoked:
        key = "This device was removed. Pair it again to continue."
    case .challengeInvalid:
        key =
            "This approval is unknown, expired, already used, or from another device. Start again."
    case .staleRevision:
        key = "Permissions changed just now. Review the current settings and try again."
    case .deviceLocked:
        key = "Unlock this device and try again."
    case .needsDeviceKey:
        key = "To approve from this device, remove it on your Mac and pair it again with Face ID or Touch ID on."
    }
    return String(
        localized: LocalizedStringResource(key, table: "Pairing", locale: locale, bundle: .module)
    )
}

/// The sentence a Mac without Touch ID shows on its loosening rows
/// (section 1): no key can be created there, and nothing else is offered.
public func touchIDUnavailableText(locale: Locale) -> String {
    String(
        localized: LocalizedStringResource(
            "Touch ID is not available on this Mac", table: "Pairing", locale: locale, bundle: .module
        )
    )
}
