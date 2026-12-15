import Foundation

/// One single-use challenge from `POST /v1/policy/challenges`, bound to
/// the calling device for 120 seconds (`docs/device-proof.md` section 3).
/// `nonce` goes into the canonical bytes exactly as issued.
public struct PolicyChallenge: Decodable, Equatable, Sendable {
    public var challengeID: String
    public var nonce: String
    public var expiresAt: String

    public init(challengeID: String, nonce: String, expiresAt: String) {
        self.challengeID = challengeID
        self.nonce = nonce
        self.expiresAt = expiresAt
    }

    enum CodingKeys: String, CodingKey {
        case challengeID = "challenge_id"
        case nonce
        case expiresAt = "expires_at"
    }
}

/// The proof a loosening PATCH carries beside the change: which challenge
/// was signed, and the DER signature over the canonical bytes, base64url
/// without padding.
public struct DeviceProof: Encodable, Equatable, Sendable {
    public var challengeID: String
    public var signature: String

    public init(challengeID: String, signature: String) {
        self.challengeID = challengeID
        self.signature = signature
    }

    enum CodingKeys: String, CodingKey {
        case challengeID = "challenge_id"
        case signature
    }
}

private struct ProofKeyRequest: Encodable {
    var proofPublicKey: String

    enum CodingKeys: String, CodingKey {
        case proofPublicKey = "proof_public_key"
    }
}

private struct ProofKeyReceipt: Decodable {
    let ok: Bool
}

private struct ScheduleApprovalModeRequest: Encodable {
    var approvalMode: ApprovalMode
    /// Nil sends no field at all: tightening needs no proof.
    var proof: DeviceProof?

    enum CodingKeys: String, CodingKey {
        case approvalMode = "approval_mode"
        case proof
    }
}

/// The device-proof half of the permission-policy routes: the challenge a
/// loosening signs, the Mac's local enrollment, and the schedule mode
/// change that carries a proof. The policy proof itself rides on
/// `setPolicyChoice` in `MaxClient+Policy.swift`.
extension MaxClient {

    /// Asks maxd for a fresh challenge to sign. Device-authenticated;
    /// the challenge is bound to this device and single-use.
    public func createPolicyChallenge() async throws -> PolicyChallenge {
        try await perform(.post, path: "v1/policy/challenges")
    }

    /// Enrolls this Mac's proof key through the local-owner route
    /// (`docs/device-proof.md` section 1): only the local device may
    /// call it, and the public key is the DER SPKI, base64url without
    /// padding. An engine without the route answers 404.
    public func enrollProofKey(publicKey: String) async throws {
        let receipt: ProofKeyReceipt = try await perform(
            .put, path: "v1/devices/self/proof-key",
            body: ProofKeyRequest(proofPublicKey: publicKey)
        )
        guard receipt.ok else { throw MaxClientError.invalidResponse }
    }

    /// Sets how risky actions run in one schedule and returns it as
    /// maxd stored it. The body carries only the new mode and, for a
    /// loosening to Full Auto, the device `proof`; tightening passes
    /// nil and sends no proof field. maxd answers 404 for an unknown
    /// id and 403 `needs_device_proof` for a loosening without a valid
    /// proof.
    public func setScheduleApprovalMode(
        scheduleID: String, mode: ApprovalMode, proof: DeviceProof?
    ) async throws -> Schedule {
        try await perform(
            .patch,
            path: "v1/schedules/\(scheduleID)",
            body: ScheduleApprovalModeRequest(approvalMode: mode, proof: proof)
        )
    }
}
