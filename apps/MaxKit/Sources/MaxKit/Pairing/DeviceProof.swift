import CryptoKit
import Foundation
import LocalAuthentication
import Security

/// Device proof for loosening permissions (`docs/device-proof.md`): one
/// Secure Enclave P-256 key per device, created at pairing, signing the
/// canonical bytes of section 3 after a fresh biometric check. The pure
/// parts (canonical bytes, base64url, failure mapping) are tested without
/// hardware; `DeviceProofKeyStore` is the thin Secure Enclave, Keychain
/// and LocalAuthentication adapter.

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
/// failure table. `authenticationFailed` is the one local outcome the
/// table does not name: the prompt returned without a match and without
/// a cancel or a lockout.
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

/// The device's proof key: created once in the Secure Enclave, its
/// enclave-encrypted `dataRepresentation` kept as binary Data in the
/// Keychain (generic password, ThisDeviceOnly; the data-protection
/// Keychain on macOS). The private key itself never leaves the enclave.
public struct DeviceProofKeyStore: Sendable {

    /// The Keychain account the key blob lives under, beside the pairing
    /// items of `PairedKeychainItem` under the same "Max" service.
    static let keychainAccount = "device-proof-key"

    public init() {}

    /// The public key to send at pairing (DER SPKI, base64url without
    /// padding), creating the key first when none is stored, or nil when
    /// this device cannot hold one: no Secure Enclave (Simulator, old
    /// hardware), no biometric sensor or none enrolled, or the Keychain
    /// would not keep the blob. A stored blob that no longer loads (a
    /// biometric change invalidated it) is deleted and a fresh key is
    /// created, which is the re-pair path of section 2. Pairing then
    /// proceeds without a key, and the device simply cannot loosen.
    public func publicKeyForPairing() -> String? {
        guard SecureEnclave.isAvailable else { return nil }
        if let blob = keychainRead() {
            if let key = try? SecureEnclave.P256.Signing.PrivateKey(
                dataRepresentation: blob, authenticationContext: LAContext()
            ) {
                return base64URLEncoded(key.publicKey.derRepresentation)
            }
            keychainDelete()
        }
        return createKey()
    }

    /// Whether a key blob is stored. Says nothing about whether the
    /// enclave still honours it; that shows at signing time.
    public func hasKey() -> Bool {
        keychainRead() != nil
    }

    /// Whether this device could create or use a proof key at all: a
    /// Secure Enclave and a biometric sensor the system can evaluate.
    /// A Mac with an enclave but no Touch ID answers false, which is
    /// what its loosening rows key their sentence off.
    public func biometricsAvailable() -> Bool {
        guard SecureEnclave.isAvailable else { return false }
        var error: NSError?
        return LAContext().canEvaluatePolicy(
            .deviceOwnerAuthenticationWithBiometrics, error: &error
        )
    }

    /// Drops the stored key blob, after unpairing or a biometric change.
    public func deleteKey() {
        keychainDelete()
    }

    /// Signs the canonical bytes after a fresh biometric check and
    /// returns the DER signature, base64url without padding. There is no
    /// passcode fallback: only `.deviceOwnerAuthenticationWithBiometrics`
    /// is ever evaluated, and the fallback button counts as a cancel.
    /// Throws the `DeviceProofFailure` the table names for what stopped
    /// it; a key the enclave no longer loads is deleted and reported as
    /// `biometricChanged`.
    public func sign(_ canonicalBytes: Data, reason: String) async throws -> String {
        guard SecureEnclave.isAvailable else {
            throw DeviceProofFailure.notAvailable
        }
        guard let blob = keychainRead() else {
            throw DeviceProofFailure.unenrolled
        }
        let context = LAContext()
        var canEvaluateError: NSError?
        guard
            context.canEvaluatePolicy(
                .deviceOwnerAuthenticationWithBiometrics, error: &canEvaluateError
            )
        else {
            throw failure(from: canEvaluateError)
        }
        do {
            _ = try await context.evaluatePolicy(
                .deviceOwnerAuthenticationWithBiometrics, localizedReason: reason
            )
        } catch let error as LAError {
            throw deviceProofFailure(for: error.code)
        }
        let key: SecureEnclave.P256.Signing.PrivateKey
        do {
            key = try SecureEnclave.P256.Signing.PrivateKey(
                dataRepresentation: blob, authenticationContext: context
            )
        } catch {
            keychainDelete()
            throw DeviceProofFailure.biometricChanged
        }
        do {
            return base64URLEncoded(try key.signature(for: canonicalBytes).derRepresentation)
        } catch {
            throw DeviceProofFailure.biometricChanged
        }
    }

    /// Creates the key once, bound to the current biometric set, and
    /// stores its blob. Nil when biometrics cannot be evaluated (a Mac
    /// with an enclave but no sensor cannot create a
    /// `.biometryCurrentSet` key), when creation fails, or when the blob
    /// cannot be stored: a public key the device cannot sign with must
    /// never reach maxd.
    private func createKey() -> String? {
        let context = LAContext()
        var canEvaluateError: NSError?
        guard
            context.canEvaluatePolicy(
                .deviceOwnerAuthenticationWithBiometrics, error: &canEvaluateError
            )
        else { return nil }
        var accessControlError: Unmanaged<CFError>?
        guard
            let accessControl = SecAccessControlCreateWithFlags(
                nil,
                kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
                [.biometryCurrentSet, .privateKeyUsage],
                &accessControlError
            ),
            let key = try? SecureEnclave.P256.Signing.PrivateKey(
                compactRepresentable: false,
                accessControl: accessControl,
                authenticationContext: context
            ),
            keychainWrite(key.dataRepresentation)
        else { return nil }
        return base64URLEncoded(key.publicKey.derRepresentation)
    }

    private func failure(from error: NSError?) -> DeviceProofFailure {
        guard let error, error.domain == LAErrorDomain,
            let code = LAError.Code(rawValue: error.code)
        else { return .notAvailable }
        return deviceProofFailure(for: code)
    }

    // MARK: - Keychain

    private func keychainQuery() -> [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: PairedKeychainItem.service,
            kSecAttrAccount as String: Self.keychainAccount,
        ]
        #if os(macOS)
            query[kSecUseDataProtectionKeychain as String] = true
        #endif
        return query
    }

    private func keychainRead() -> Data? {
        var query = keychainQuery()
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess else {
            return nil
        }
        return result as? Data
    }

    private func keychainWrite(_ blob: Data) -> Bool {
        let update: [String: Any] = [
            kSecValueData as String: blob,
            kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
        ]
        let status = SecItemUpdate(keychainQuery() as CFDictionary, update as CFDictionary)
        if status == errSecSuccess {
            return true
        }
        guard status == errSecItemNotFound else { return false }
        var attributes = keychainQuery()
        for (key, value) in update {
            attributes[key] = value
        }
        return SecItemAdd(attributes as CFDictionary, nil) == errSecSuccess
    }

    private func keychainDelete() {
        SecItemDelete(keychainQuery() as CFDictionary)
    }
}
