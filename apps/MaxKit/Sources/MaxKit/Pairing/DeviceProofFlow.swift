import Foundation

/// Whether switching an approval mode loosens it: only Ask Risky to
/// Full Auto does (`docs/device-proof.md` section 4). Tightening, and a
/// mode that stays, never need a proof.
public func approvalModeIsLoosening(from old: ApprovalMode, to new: ApprovalMode) -> Bool {
    old == .askRisky && new == .fullAuto
}

/// The sign-then-send flow one loosening runs, with its three side
/// effects behind closures so tests drive it without a Secure Enclave,
/// a biometric prompt or an engine: learn this device's id, fetch a
/// challenge, sign the canonical bytes. `live(client:keyStore:)` wires
/// the real ones.
public struct DeviceProofFlow: Sendable {
    let currentDeviceID: @Sendable () async throws -> Int
    let createChallenge: @Sendable () async throws -> PolicyChallenge
    let sign: @Sendable (Data, String) async throws -> String
    let hasLocalKey: @Sendable () -> Bool

    public init(
        currentDeviceID: @escaping @Sendable () async throws -> Int,
        createChallenge: @escaping @Sendable () async throws -> PolicyChallenge,
        sign: @escaping @Sendable (Data, String) async throws -> String,
        hasLocalKey: @escaping @Sendable () -> Bool
    ) {
        self.currentDeviceID = currentDeviceID
        self.createChallenge = createChallenge
        self.sign = sign
        self.hasLocalKey = hasLocalKey
    }

    /// The flow against a real engine and this device's key: the device
    /// id is the current row of `GET /v1/devices`, the challenge comes
    /// from `POST /v1/policy/challenges`, and signing prompts for Face
    /// ID or Touch ID with no passcode fallback.
    public static func live(client: MaxClient, keyStore: DeviceProofKeyStore) -> DeviceProofFlow {
        DeviceProofFlow(
            currentDeviceID: {
                let devices = try await client.devices()
                guard let current = devices.first(where: { $0.current }) else {
                    throw DeviceProofFailure.unenrolled
                }
                return current.id
            },
            createChallenge: { try await client.createPolicyChallenge() },
            sign: { bytes, reason in try await keyStore.sign(bytes, reason: reason) },
            hasLocalKey: { keyStore.hasKey() }
        )
    }

    /// Signs one loosening and sends it through `send`, which carries
    /// the proof beside the change. On a 403 `needs_device_proof` the
    /// whole flow runs once more with a fresh challenge and a fresh
    /// prompt (section 3); a second refusal, and a 401, throw the
    /// `DeviceProofFailure` the section 5 table names. A signing
    /// failure throws before anything is sent.
    public func loosening<T>(
        target: DeviceProofTarget,
        purpose: DeviceProofPurpose,
        old: String,
        new: String,
        reason: String,
        send: @Sendable (DeviceProof) async throws -> T
    ) async throws -> T {
        do {
            return try await attempt(
                target: target, purpose: purpose, old: old, new: new,
                reason: reason, send: send
            )
        } catch let error as MaxClientError {
            guard Self.isNeedsDeviceProof(error) else {
                throw Self.mapped(error, hasLocalKey: hasLocalKey())
            }
        }
        do {
            return try await attempt(
                target: target, purpose: purpose, old: old, new: new,
                reason: reason, send: send
            )
        } catch let error as MaxClientError {
            throw Self.mapped(error, hasLocalKey: hasLocalKey())
        }
    }

    /// One challenge, one prompt, one send.
    private func attempt<T>(
        target: DeviceProofTarget,
        purpose: DeviceProofPurpose,
        old: String,
        new: String,
        reason: String,
        send: @Sendable (DeviceProof) async throws -> T
    ) async throws -> T {
        let deviceID = try await currentDeviceID()
        let challenge = try await createChallenge()
        let bytes = deviceProofCanonicalBytes(
            deviceID: deviceID,
            target: target,
            old: old,
            new: new,
            revision: nil,
            purpose: purpose,
            nonce: challenge.nonce
        )
        let signature = try await sign(bytes, reason)
        return try await send(
            DeviceProof(challengeID: challenge.challengeID, signature: signature)
        )
    }

    /// Whether the engine refused for want of a valid proof, the one
    /// refusal a fresh challenge can cure.
    static func isNeedsDeviceProof(_ error: MaxClientError) -> Bool {
        guard case .http(let statusCode, let body) = error, statusCode == 403,
            let failure = PolicyFailure(statusCode: statusCode, wire: Data(body.utf8))
        else { return false }
        return failure.reason == .needsDeviceProof
    }

    /// The section 5 failure one engine refusal means, or the refusal
    /// itself when the table does not name it.
    static func mapped(_ error: MaxClientError, hasLocalKey: Bool) -> Error {
        guard case .http(let statusCode, let body) = error else { return error }
        let code = PolicyFailure(statusCode: statusCode, wire: Data(body.utf8))?.code
        guard
            let failure = deviceProofFailure(
                statusCode: statusCode, code: code, hasLocalKey: hasLocalKey
            )
        else { return error }
        return failure
    }
}

/// What one Mac enrollment attempt did, for the launch that ran it.
public enum MacProofEnrollment: Equatable, Sendable {
    /// A key was already stored; nothing was sent.
    case alreadyEnrolled
    /// A key was created and the engine stored its public half.
    case enrolled
    /// No Secure Enclave or no Touch ID: nothing was created.
    case unsupported
    /// The engine has no enrollment route yet (404); the created key
    /// was dropped, so the next launch tries again.
    case engineTooOld
    /// Sending failed; the created key was dropped for a fresh retry.
    case failed
}

/// Enrolls the Mac's proof key through the local-owner route (section
/// 1), with the key store and the send behind closures for tests. A key
/// whose public half the engine did not store must not stay behind:
/// the next launch would see it, skip enrollment, and every loosening
/// would sign with a key maxd never enrolled. So any failed send
/// deletes the created key.
public func enrollMacProofKey(
    hasKey: @Sendable () -> Bool,
    createKey: @Sendable () -> String?,
    deleteKey: @Sendable () -> Void,
    send: @Sendable (String) async throws -> Void
) async -> MacProofEnrollment {
    if hasKey() {
        return .alreadyEnrolled
    }
    guard let publicKey = createKey() else {
        return .unsupported
    }
    do {
        try await send(publicKey)
        return .enrolled
    } catch let error as MaxClientError {
        deleteKey()
        if case .http(let statusCode, _) = error, statusCode == 404 {
            return .engineTooOld
        }
        return .failed
    } catch {
        deleteKey()
        return .failed
    }
}

/// The launch-time enrollment against a real engine and key store:
/// silent in every outcome, because a Mac that cannot enroll simply
/// cannot loosen, and the loosening rows say so.
public func enrollMacProofKey(
    client: MaxClient, keyStore: DeviceProofKeyStore
) async -> MacProofEnrollment {
    await enrollMacProofKey(
        hasKey: { keyStore.hasKey() },
        createKey: { keyStore.publicKeyForPairing() },
        deleteKey: { keyStore.deleteKey() },
        send: { publicKey in try await client.enrollProofKey(publicKey: publicKey) }
    )
}

/// The words a loosening failure shows by its switch or row: the
/// section 5 sentence, except that a Mac without Touch ID names that
/// instead of the generic not-available line (section 1).
public func looseningFailureText(for error: Error, locale: Locale) -> String {
    guard let failure = error as? DeviceProofFailure else {
        return decisionErrorMessage(for: error)
    }
    #if os(macOS)
        if failure == .notAvailable {
            return touchIDUnavailableText(locale: locale)
        }
    #endif
    return deviceProofFailureText(failure, locale: locale)
}
