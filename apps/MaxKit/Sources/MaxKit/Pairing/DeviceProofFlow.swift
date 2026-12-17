import Foundation

/// The biometric prompt's reason for saving a secret (task 576).
public func secretSaveReason() -> String {
    String(
        localized: LocalizedStringResource("Save this secret to your vault", table: "Pairing", bundle: .module)
    )
}

/// The biometric prompt's reason for always allowing one site (task
/// 246): it names the exact `scheme://host` the rule would cover, the
/// same words the card's third option carries.
public func alwaysAllowSiteReason(site: String) -> String {
    String(
        localized: LocalizedStringResource("Always allow \(site)", table: "Chat", bundle: .module)
    )
}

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
    #if os(macOS)
        private var macProof: MacProofSession?
    #endif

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
        #if os(macOS)
            if let local = liveMac(client: client, keyStore: keyStore) { return local }
        #endif
        return genericLive(client: client, keyStore: keyStore)
    }

    #if os(macOS)
        /// Exercise the real transport and row checks with a fake biometric signer.
        static func liveMac(
            client: MaxClient, keyStore: DeviceProofKeyStore, signer: MacProofSession.Signer? = nil
        ) -> Self? {
            guard let mac = MacProofSession(client: client, keyStore: keyStore, signer: signer)
            else { return nil }
            var flow = genericLive(client: client, keyStore: keyStore)
            flow.macProof = mac
            return flow
        }
    #endif

    private static func genericLive(client: MaxClient, keyStore: DeviceProofKeyStore) -> Self {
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
            hasLocalKey: { keyStore.keyPresence() != .absent }
        )
    }

    /// Signs one loosening and sends it through `send`, which carries
    /// the proof beside the change. `revision` is the policy revision
    /// for purpose `policy` and nil otherwise, as the canonical bytes
    /// name it. On a 403 `needs_device_proof` the whole flow runs once
    /// more with a fresh challenge and a fresh prompt (section 3); a
    /// second refusal, and a 401, throw the `DeviceProofFailure` the
    /// section 5 table names. A policy 412 passes through unchanged,
    /// so the Permissions screen reloads as it does today. On a Mac both
    /// attempts keep the verified key and local identity. A signing failure
    /// throws before the change is sent.
    public func loosening<T>(
        target: DeviceProofTarget,
        purpose: DeviceProofPurpose,
        old: String,
        new: String,
        revision: Int?,
        reason: String,
        send: @Sendable (DeviceProof) async throws -> T
    ) async throws -> T {
        let preparation = try await prepare()
        do {
            return try await attempt(
                preparation: preparation,
                target: target, purpose: purpose, old: old, new: new,
                revision: revision, reason: reason, send: send
            )
        } catch let error as MaxClientError {
            guard Self.isNeedsDeviceProof(error) else {
                throw Self.mapped(error, hasLocalKey: hasLocalKey())
            }
        }
        do {
            try await preparation?.validate()
        } catch let error as MaxClientError {
            throw Self.mapped(error, hasLocalKey: hasLocalKey())
        }
        do {
            return try await attempt(
                preparation: preparation,
                target: target, purpose: purpose, old: old, new: new,
                revision: revision, reason: reason, send: send
            )
        } catch let error as MaxClientError {
            throw Self.mapped(error, hasLocalKey: hasLocalKey())
        }
    }

    /// Always allows one site from an approval card (task 246). Plain
    /// approvals decide by bearer alone (task 717); creating a site rule
    /// is the one approval decision that still loosens, so it signs
    /// first: the signed content binds the exact `scheme://host`
    /// (`allowed+site_rule:{scheme}://{host}`), and a plain-Allow
    /// signature never verifies for it. A device with no key cannot
    /// sign and throws the section 5 failure without sending anything.
    public func alwaysAllowingSite<T>(
        approvalID: String,
        site: String,
        reason: String,
        send: @Sendable (DeviceProof) async throws -> T
    ) async throws -> T {
        try await loosening(
            target: .approval(id: approvalID),
            purpose: .approvalDecision,
            old: "pending",
            new: "allowed+site_rule:\(site)",
            revision: nil,
            reason: reason,
            send: send
        )
    }

    private func mayTryBearerFirst() async throws -> Bool {
        #if os(macOS)
            if let macProof { return try await macProof.mayTryBearerFirst() }
        #endif
        return !secretSaveStartsWithProof(hasLocalKey: hasLocalKey())
    }

    private func sendBeforeProof<T>(
        _ send: @Sendable (DeviceProof?) async throws -> T
    ) async throws -> T? {
        do {
            return .some(try await send(nil))
        } catch let error as MaxClientError {
            if Self.refusalReason(error) == .needsDeviceKey {
                throw DeviceProofFailure.needsDeviceKey
            }
            guard Self.isNeedsDeviceProof(error) else { throw error }
            return nil
        }
    }

    /// Saves one secret card, which still needs its proof (task 576). A
    /// device with a proof key signs target `secret_request:{id}`, old
    /// `pending`, new `saved`, purpose `secret_save` in the first request,
    /// with no wasted bearer-only 403 round trip; a keyless device has
    /// nothing to sign and tries bearer first. A 403 `needs_device_proof`
    /// retries once with a fresh challenge, and a 403 `needs_device_key`
    /// throws without a prompt. The signature binds the card, never the
    /// value.
    public func saving<T>(
        requestID: String,
        reason: String,
        send: @Sendable (DeviceProof?) async throws -> T
    ) async throws -> T {
        if try await mayTryBearerFirst(), let result = try await sendBeforeProof(send) {
            return result
        }
        return try await loosening(
            target: .secretRequest(id: requestID),
            purpose: .secretSave,
            old: "pending",
            new: "saved",
            revision: nil,
            reason: reason,
            send: { proof in try await send(proof) }
        )
    }

    private struct Preparation {
        let deviceID: Int
        let validate: @Sendable () async throws -> Void
        let sign: @Sendable (Data, String) async throws -> String
    }

    private func prepare() async throws -> Preparation? {
        #if os(macOS)
            if let macProof {
                do {
                    let binding = try await macProof.enroll()
                    return Preparation(
                        deviceID: binding.deviceID,
                        validate: { try await macProof.validate(binding) },
                        sign: { bytes, reason in
                            try await macProof.sign(bytes, reason: reason, binding: binding)
                        }
                    )
                } catch let error as MaxClientError {
                    throw Self.mapped(error, hasLocalKey: hasLocalKey())
                }
            }
        #endif
        return nil
    }

    /// One challenge, one prompt, one send.
    private func attempt<T>(
        preparation: Preparation?,
        target: DeviceProofTarget,
        purpose: DeviceProofPurpose,
        old: String,
        new: String,
        revision: Int?,
        reason: String,
        send: @Sendable (DeviceProof) async throws -> T
    ) async throws -> T {
        let deviceID: Int
        if let preparation {
            deviceID = preparation.deviceID
        } else {
            deviceID = try await currentDeviceID()
        }
        let challenge = try await createChallenge()
        try await preparation?.validate()
        let bytes = deviceProofCanonicalBytes(
            deviceID: deviceID,
            target: target,
            old: old,
            new: new,
            revision: revision,
            purpose: purpose,
            nonce: challenge.nonce
        )
        let signature = try await (preparation?.sign ?? sign)(bytes, reason)
        try Task.checkCancellation()
        return try await send(
            DeviceProof(challengeID: challenge.challengeID, signature: signature)
        )
    }

    /// Whether the engine refused for want of a valid proof, the one
    /// refusal a fresh challenge can cure.
    static func isNeedsDeviceProof(_ error: MaxClientError) -> Bool {
        refusalReason(error) == .needsDeviceProof
    }

    /// The engine's typed reason behind a 403, or nil for any other
    /// answer. The policy route's refusal arrives already typed; the
    /// chat, schedule and approval routes answer the raw HTTP error.
    static func refusalReason(_ error: MaxClientError) -> PolicyFailure.Reason? {
        switch error {
        case .policy(let refusal):
            return refusal.statusCode == 403 ? refusal.reason : nil
        case .http(let statusCode, let body):
            guard statusCode == 403,
                let failure = PolicyFailure(statusCode: statusCode, wire: Data(body.utf8))
            else { return nil }
            return failure.reason
        default:
            return nil
        }
    }

    /// The section 5 failure one engine refusal means, or the refusal
    /// itself when the table does not name it. A typed policy refusal
    /// passes through except for `needs_device_proof`: the Permissions
    /// screen handles its 412 by reloading, as it does today.
    static func mapped(_ error: MaxClientError, hasLocalKey: Bool) -> Error {
        switch error {
        case .policy(let refusal):
            guard refusal.reason == .needsDeviceProof,
                let failure = deviceProofFailure(
                    statusCode: refusal.statusCode, code: refusal.code,
                    hasLocalKey: hasLocalKey
                )
            else { return error }
            return failure
        case .deviceTokenRejected:
            return DeviceProofFailure.revoked
        case .http(let statusCode, let body):
            let code = PolicyFailure(statusCode: statusCode, wire: Data(body.utf8))?.code
            guard
                let failure = deviceProofFailure(
                    statusCode: statusCode, code: code, hasLocalKey: hasLocalKey
                )
            else { return error }
            return failure
        default:
            return error
        }
    }
}

/// The words a loosening failure shows by its switch or row: the
/// section 5 sentence, except that a Mac without Touch ID names that
/// instead of the generic not-available line (section 1).
public func looseningFailureText(for error: Error, locale: Locale) -> String {
    guard let failure = error as? DeviceProofFailure else {
        return ownerFacingErrorText(for: error)
    }
    #if os(macOS)
        if failure == .notAvailable {
            return touchIDUnavailableText(locale: locale)
        }
    #endif
    return deviceProofFailureText(failure, locale: locale)
}
