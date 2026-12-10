import Foundation

private struct PairingDecisionRequest: Encodable {
    var allow: Bool
}

/// The pairing and device routes of task 83's engine contract.
///
/// Creating a code, listing pending pairings and deciding one are local-only
/// on maxd; the device list answers any active device, and only a paired
/// device can be revoked.
extension MaxClient {

    /// Creates a one-time pairing code that lives five minutes. A new code
    /// replaces the old one. The returned `url` is nil when maxd has no
    /// public tailnet address configured.
    public func createPairing() async throws -> PairingCode {
        try await perform(.post, path: "v1/pairing")
    }

    /// The devices waiting for the owner to confirm pairing.
    public func pendingPairings() async throws -> [PendingDevice] {
        try await perform(.get, path: "v1/pairing/pending")
    }

    /// Allows or denies one pending pairing. Silence for 120 seconds, or a
    /// deny, revokes the device on maxd.
    public func decidePairing(id: Int, allow: Bool) async throws {
        var request = try authorizedRequest(
            method: .post, path: "v1/pairing/pending/\(id)/decision", query: []
        )
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(PairingDecisionRequest(allow: allow))
        let (data, response) = try await session.data(for: request)
        try check(response: response, body: data)
    }

    /// Every device that can use Max, this Mac included.
    public func devices() async throws -> [Device] {
        try await perform(.get, path: "v1/devices")
    }

    /// Revokes one paired device. maxd answers 409 for the local device,
    /// which cannot be revoked.
    public func revokeDevice(id: Int) async throws {
        let request = try authorizedRequest(
            method: .delete, path: "v1/devices/\(id)", query: []
        )
        let (data, response) = try await session.data(for: request)
        try check(response: response, body: data)
    }
}
