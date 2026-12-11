import Foundation

private struct PairingDecisionRequest: Encodable {
    var allow: Bool
}

private struct RenameDeviceRequest: Encodable {
    var name: String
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
        try await performVoid(
            .post, path: "v1/pairing/pending/\(id)/decision",
            body: PairingDecisionRequest(allow: allow)
        )
    }

    /// Every device that can use Max, this Mac included.
    public func devices() async throws -> [Device] {
        try await perform(.get, path: "v1/devices")
    }

    /// Revokes one paired device. maxd answers 409 for the local device,
    /// which cannot be revoked.
    public func revokeDevice(id: Int) async throws {
        try await performVoid(.delete, path: "v1/devices/\(id)")
    }

    /// Renames one device in maxd, so both apps show the owner's name for
    /// it. The name must already pass `deviceRenameName`.
    public func renameDevice(id: Int, name: String) async throws {
        try await performVoid(
            .patch, path: "v1/devices/\(id)", body: RenameDeviceRequest(name: name)
        )
    }
}
