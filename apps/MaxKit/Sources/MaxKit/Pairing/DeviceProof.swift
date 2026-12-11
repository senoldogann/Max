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
    case conversation(id: String)
    case schedule(id: String)

    /// The `target` line of the canonical bytes.
    public var wireValue: String {
        switch self {
        case .policy(let category): return "policy:\(category)"
        case .conversation(let id): return "conversation:\(id)"
        case .schedule(let id): return "schedule:\(id)"
        }
    }
}

/// Why a proof is being signed, as the canonical bytes name it.
public enum DeviceProofPurpose: String, Equatable, Sendable {
    case policy
    case conversationMode = "conversation_mode"
    case scheduleMode = "schedule_mode"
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
/// key, so `hasLocalKey` picks the row.
public func deviceProofFailure(
    statusCode: Int, code: String?, hasLocalKey: Bool
) -> DeviceProofFailure? {
    switch (statusCode, code) {
    case (403, "needs_device_proof"):
        return hasLocalKey ? .challengeInvalid : .unenrolled
    case (401, _):
        return .revoked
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
    }
    return String(
        localized: LocalizedStringResource(key, locale: locale, bundle: .module)
    )
}

/// The sentence a Mac without Touch ID shows on its loosening rows
/// (section 1): no key can be created there, and nothing else is offered.
public func touchIDUnavailableText(locale: Locale) -> String {
    String(
        localized: LocalizedStringResource(
            "Touch ID is not available on this Mac", locale: locale, bundle: .module
        )
    )
}
