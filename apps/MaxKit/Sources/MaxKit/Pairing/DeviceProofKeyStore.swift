import CryptoKit
import Foundation
import LocalAuthentication
import Security

/// Whether this device holds a proof key, as far as the Keychain can
/// say right now. A locked device cannot read its Keychain item, which
/// is not having no key: `locked` must never read as unenrolled, or the
/// owner is told to re-pair a device that only needs unlocking.
public enum DeviceProofKeyPresence: Equatable, Sendable {
    case present
    case absent
    case locked
    case unavailable
}

/// What one key load or signature error means: the failure to show,
/// and whether the stored blob is dead and must be deleted. The blob
/// is deleted only when the key itself is gone: invalidated by a
/// biometric change, or the item is not found. Every other error (a
/// stale context, a locked device, a transient refusal) keeps it.
public struct DeviceProofKeyErrorOutcome: Equatable, Sendable {
    public let failure: DeviceProofFailure
    public let deletesKey: Bool

    public init(failure: DeviceProofFailure, deletesKey: Bool) {
        self.failure = failure
        self.deletesKey = deletesKey
    }
}

/// The outcome one load or signing error means, by its error domain and
/// code. Both branches map through here, so a signature-time
/// invalidation deletes the dead blob exactly as a load-time one does
/// and the next attempt shows the detect, delete, re-pair path.
///
/// `errSecAuthFailed` after a successful biometric evaluation means the
/// key's `.biometryCurrentSet` access control no longer matches the
/// enrolled set: the key is invalidated and can never sign again.
public func deviceProofKeyErrorOutcome(
    domain: String, code: Int
) -> DeviceProofKeyErrorOutcome {
    if domain == LAErrorDomain, let laCode = LAError.Code(rawValue: code) {
        return DeviceProofKeyErrorOutcome(
            failure: deviceProofFailure(for: laCode), deletesKey: false
        )
    }
    guard domain == NSOSStatusErrorDomain || domain == "com.apple.security" else {
        return DeviceProofKeyErrorOutcome(failure: .notAvailable, deletesKey: false)
    }
    switch OSStatus(code) {
    case errSecItemNotFound:
        return DeviceProofKeyErrorOutcome(failure: .unenrolled, deletesKey: true)
    case errSecAuthFailed:
        return DeviceProofKeyErrorOutcome(failure: .biometricChanged, deletesKey: true)
    case errSecInteractionNotAllowed:
        return DeviceProofKeyErrorOutcome(failure: .deviceLocked, deletesKey: false)
    case errSecUserCanceled:
        return DeviceProofKeyErrorOutcome(failure: .cancelled, deletesKey: false)
    default:
        return DeviceProofKeyErrorOutcome(failure: .notAvailable, deletesKey: false)
    }
}

/// The outcome one thrown load or signing error means, unwrapping the
/// CoreFoundation error CryptoKit carries for Secure Enclave failures.
func deviceProofKeyErrorOutcome(for error: Error) -> DeviceProofKeyErrorOutcome {
    if let laError = error as? LAError {
        return DeviceProofKeyErrorOutcome(
            failure: deviceProofFailure(for: laError.code), deletesKey: false
        )
    }
    if let cryptoError = error as? CryptoKitError,
        case .underlyingCoreFoundationError(let cfError) = cryptoError
    {
        return deviceProofKeyErrorOutcome(
            domain: CFErrorGetDomain(cfError) as String,
            code: CFErrorGetCode(cfError)
        )
    }
    let nsError = error as NSError
    return deviceProofKeyErrorOutcome(domain: nsError.domain, code: nsError.code)
}

/// One read of the stored key blob: the blob, or why there is none to
/// read. `absent` is the only answer that may create a key; `locked`
/// and `failed` keep whatever is stored untouched.
enum DeviceProofBlobRead: Equatable, Sendable {
    case found(Data)
    case absent
    case locked
    case failed
}

/// Loading a stored blob to learn its public key, or why it failed.
enum DeviceProofBlobLoad: Equatable, Sendable {
    case loaded(publicKey: String)
    case failed(DeviceProofKeyErrorOutcome)
}

/// A freshly created key: public half to enroll, blob to store.
struct DeviceProofCreatedKey: Equatable, Sendable {
    var publicKey: String
    var blob: Data
}

/// The device's proof key: created once in the Secure Enclave, its
/// enclave-encrypted `dataRepresentation` kept as binary Data in the
/// Keychain (generic password, ThisDeviceOnly; the data-protection
/// Keychain on macOS). The private key itself never leaves the enclave.
///
/// Every instance shares one lock, and key creation, deletion and blob
/// reads run under it: two concurrent `publicKeyForPairing()` calls
/// cannot both find no key and create two. The biometric prompt in
/// `sign` runs outside the lock; its blob read and deletion take it.
public struct DeviceProofKeyStore: Sendable {

    /// The Keychain account the key blob lives under, beside the pairing
    /// items of `PairedKeychainItem` under the same "Max" service.
    static let keychainAccount = "device-proof-key"

    /// Serializes key creation and deletion across every instance.
    private static let lock = NSLock()

    private let readBlob: @Sendable () -> DeviceProofBlobRead
    private let writeBlob: @Sendable (Data) -> Bool
    private let deleteBlob: @Sendable () -> Void
    private let loadBlob: @Sendable (Data) -> DeviceProofBlobLoad
    private let makeKey: @Sendable () -> DeviceProofCreatedKey?

    public init() {
        self.init(
            readBlob: { Self.liveReadBlob() },
            writeBlob: { Self.liveWriteBlob($0) },
            deleteBlob: { Self.liveDeleteBlob() },
            loadBlob: { Self.liveLoadBlob($0) },
            makeKey: { Self.liveMakeKey() }
        )
    }

    /// The store over stubbed side effects, so tests can drive key
    /// creation, locking and error handling without hardware.
    init(
        readBlob: @escaping @Sendable () -> DeviceProofBlobRead,
        writeBlob: @escaping @Sendable (Data) -> Bool,
        deleteBlob: @escaping @Sendable () -> Void,
        loadBlob: @escaping @Sendable (Data) -> DeviceProofBlobLoad,
        makeKey: @escaping @Sendable () -> DeviceProofCreatedKey?
    ) {
        self.readBlob = readBlob
        self.writeBlob = writeBlob
        self.deleteBlob = deleteBlob
        self.loadBlob = loadBlob
        self.makeKey = makeKey
    }

    /// The public key to send at pairing (DER SPKI, base64url without
    /// padding), creating the key first when none is stored, or nil when
    /// this device cannot hold one: no Secure Enclave, no biometric
    /// sensor or none enrolled, or the Keychain would not keep the
    /// blob. A stored blob whose key is gone is deleted and a fresh key
    /// created, the re-pair path of section 2; a blob that merely could
    /// not be read or loaded right now (locked, transient error) is
    /// kept and nil answered, so pairing never replaces an enrolled
    /// key it could not inspect. The device then cannot loosen.
    public func publicKeyForPairing() -> String? {
        Self.lock.lock()
        defer { Self.lock.unlock() }
        switch readBlob() {
        case .found(let blob):
            switch loadBlob(blob) {
            case .loaded(let publicKey):
                return publicKey
            case .failed(let outcome) where outcome.deletesKey:
                deleteBlob()
            case .failed:
                return nil
            }
        case .absent:
            break
        case .locked, .failed:
            return nil
        }
        guard let created = makeKey(), writeBlob(created.blob) else {
            return nil
        }
        return created.publicKey
    }

    /// Whether a key blob is stored, distinguishing a locked device
    /// from an unenrolled one. Says nothing about whether the enclave
    /// still honours the key; that shows at signing time.
    public func keyPresence() -> DeviceProofKeyPresence {
        Self.lock.lock()
        defer { Self.lock.unlock() }
        switch readBlob() {
        case .found: return .present
        case .absent: return .absent
        case .locked: return .locked
        case .failed: return .unavailable
        }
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
        Self.lock.lock()
        defer { Self.lock.unlock() }
        deleteBlob()
    }

    /// Signs the canonical bytes after a fresh biometric check and
    /// returns the DER signature, base64url without padding. There is no
    /// passcode fallback: only `.deviceOwnerAuthenticationWithBiometrics`
    /// is ever evaluated, and the fallback button counts as a cancel.
    /// Throws the `DeviceProofFailure` the table names for what stopped
    /// it; a key the enclave no longer loads or signs with is deleted
    /// when the error says it is gone, and kept otherwise.
    public func sign(_ canonicalBytes: Data, reason: String) async throws -> String {
        guard SecureEnclave.isAvailable else {
            throw DeviceProofFailure.notAvailable
        }
        let blob = try storedBlob()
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
            throw recordKeyError(error)
        }
        do {
            return base64URLEncoded(try key.signature(for: canonicalBytes).derRepresentation)
        } catch {
            throw recordKeyError(error)
        }
    }

    /// The stored blob, or the failure its absence means: no item is
    /// unenrolled, a locked device is told to unlock, and any other
    /// Keychain refusal keeps the blob and answers not-available.
    private func storedBlob() throws -> Data {
        Self.lock.lock()
        defer { Self.lock.unlock() }
        switch readBlob() {
        case .found(let blob):
            return blob
        case .absent:
            throw DeviceProofFailure.unenrolled
        case .locked:
            throw DeviceProofFailure.deviceLocked
        case .failed:
            throw DeviceProofFailure.notAvailable
        }
    }

    /// Maps one load or signing error, deleting the blob first when the
    /// error says the key itself is gone.
    private func recordKeyError(_ error: Error) -> DeviceProofFailure {
        let outcome = deviceProofKeyErrorOutcome(for: error)
        if outcome.deletesKey {
            deleteKey()
        }
        return outcome.failure
    }

    private func failure(from error: NSError?) -> DeviceProofFailure {
        guard let error, error.domain == LAErrorDomain,
            let code = LAError.Code(rawValue: error.code)
        else { return .notAvailable }
        return deviceProofFailure(for: code)
    }

    // MARK: - Live Secure Enclave and Keychain

    /// Creates the key once, bound to the current biometric set. Nil
    /// when biometrics cannot be evaluated (a Mac with an enclave but
    /// no sensor cannot create a `.biometryCurrentSet` key) or when
    /// creation fails. The caller stores the blob and only then hands
    /// out the public key: a public key the device cannot sign with
    /// must never reach maxd.
    private static func liveMakeKey() -> DeviceProofCreatedKey? {
        guard SecureEnclave.isAvailable else { return nil }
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
            )
        else { return nil }
        return DeviceProofCreatedKey(
            publicKey: base64URLEncoded(key.publicKey.derRepresentation),
            blob: key.dataRepresentation
        )
    }

    private static func liveLoadBlob(_ blob: Data) -> DeviceProofBlobLoad {
        do {
            let key = try SecureEnclave.P256.Signing.PrivateKey(
                dataRepresentation: blob, authenticationContext: LAContext()
            )
            return .loaded(publicKey: base64URLEncoded(key.publicKey.derRepresentation))
        } catch {
            return .failed(deviceProofKeyErrorOutcome(for: error))
        }
    }

    private static func keychainQuery() -> [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: PairedKeychainItem.service,
            kSecAttrAccount as String: keychainAccount,
        ]
        #if os(macOS)
            query[kSecUseDataProtectionKeychain as String] = true
        #endif
        return query
    }

    private static func liveReadBlob() -> DeviceProofBlobRead {
        var query = keychainQuery()
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        switch SecItemCopyMatching(query as CFDictionary, &result) {
        case errSecSuccess:
            guard let blob = result as? Data else { return .failed }
            return .found(blob)
        case errSecItemNotFound:
            return .absent
        case errSecInteractionNotAllowed:
            return .locked
        default:
            return .failed
        }
    }

    private static func liveWriteBlob(_ blob: Data) -> Bool {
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

    private static func liveDeleteBlob() {
        SecItemDelete(keychainQuery() as CFDictionary)
    }
}
