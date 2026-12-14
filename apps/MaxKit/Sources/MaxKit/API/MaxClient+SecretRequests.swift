import Foundation

private struct SecretSaveRequest: Encodable {
    /// The value the owner typed into the card. It rides this one
    /// request to the Mac's vault seam and is kept nowhere in the app:
    /// the card clears its field as soon as the save is sent.
    var value: String
    /// Nil sends no field at all: a device with no proof key saves by
    /// bearer until maxd answers 403 `needs_device_proof`.
    var proof: DeviceProof?

    enum CodingKeys: String, CodingKey {
        case value
        case proof
    }
}

/// The secret-card routes: the pending list, the signed save and the
/// cancel. The save answers the settled card, never the value.
extension MaxClient {

    /// The secret cards in one status, newest first.
    public func listSecretRequests(
        status: SecretRequestStatus, limit: Int
    ) async throws -> [SecretRequest] {
        try await perform(
            .get,
            path: "v1/secret-requests",
            query: [
                URLQueryItem(name: "status", value: status.rawValue),
                URLQueryItem(name: "limit", value: String(limit)),
            ]
        )
    }

    /// Saves the owner's value to the vault on the Mac, carrying the
    /// device `proof` when maxd requires one. maxd answers 403
    /// `needs_device_proof` when this device has a proof key and the
    /// proof is missing or invalid, 403 `needs_device_key` for a save
    /// from a paired device with no key while another device has one,
    /// 503 `vault_unavailable` while the vault cannot take it (the
    /// card stays pending), and 409 when the card is no longer pending.
    public func saveSecret(
        id: String, value: String, proof: DeviceProof?
    ) async throws -> SecretRequest {
        try await perform(
            .post,
            path: "v1/secret-requests/\(id)/save",
            body: SecretSaveRequest(value: value, proof: proof)
        )
    }

    /// Cancels one pending card. Tightening: no proof, ever.
    public func cancelSecret(id: String) async throws -> SecretRequest {
        try await perform(.post, path: "v1/secret-requests/\(id)/cancel")
    }
}
