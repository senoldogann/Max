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

private struct PolicyChoiceProofRequest: Encodable {
    var choice: String
    /// Nil sends no field at all: tightening needs no proof, and an
    /// engine without device proof still accepts the change.
    var proof: DeviceProof?
}

/// The device-proof half of the permission-policy routes. The policy
/// model and the plain category PATCH are task 155, which is not in this
/// branch's base, so the proof-carrying PATCH below takes the wire
/// strings and decodes the answer as whatever policy type the caller
/// names; once 155 lands, its `setPolicyChoice` gains this proof and
/// this overload folds into it.
extension MaxClient {

    /// Asks maxd for a fresh challenge to sign. Device-authenticated;
    /// the challenge is bound to this device and single-use.
    public func createPolicyChallenge() async throws -> PolicyChallenge {
        try await perform(.post, path: "v1/policy/challenges")
    }

    /// Stores one category choice, with the device proof a loosening
    /// needs and the revision the change must match (`If-Match`). A
    /// loosening without a valid proof answers 403
    /// `needs_device_proof`; `deviceProofFailure(statusCode:code:hasLocalKey:)`
    /// words that refusal for the owner.
    public func setPolicyChoice<Policy: Decodable>(
        _ choice: String, forCategory category: String, revision: Int,
        proof: DeviceProof?
    ) async throws -> Policy {
        let path = "v1/policy/categories/\(category)"
        var request = try authorizedRequest(method: .patch, path: path, query: [])
        request.setValue("\"\(revision)\"", forHTTPHeaderField: "If-Match")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(
            PolicyChoiceProofRequest(choice: choice, proof: proof)
        )
        return try await decode(try await send(request, path: path))
    }
}
