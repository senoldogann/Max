import Foundation

private struct PushPreferenceBody: Encodable { let enabled: Bool }

/// `GET /v1/push-preferences` and `PUT /v1/push-preferences/{kind}` (task 334),
/// behind the `push_preferences` version feature and guarded-routes.json.
extension MaxClient {
    /// The four switches; throws `EngineCapabilityMissing` without a request
    /// when `engine` does not list `push_preferences`.
    public func pushPreferences(engine: VersionOut) async throws -> PushPreferences {
        try engine.require(.pushPreferences)
        return try await perform(.get, path: "v1/push-preferences")
    }

    /// Saves one switch; throws `PushPreferenceLocked` on the 409
    /// `approval_waiting`, and `EngineCapabilityMissing` without a request
    /// when `engine` does not list `push_preferences`.
    public func setPushPreference(
        kind: PushPreferenceKind, enabled: Bool, engine: VersionOut
    ) async throws -> PushPreferences {
        try engine.require(.pushPreferences)
        do {
            return try await perform(
                .put, path: "v1/push-preferences/\(kind.rawValue)",
                body: PushPreferenceBody(enabled: enabled)
            )
        } catch MaxClientError.http(let statusCode, let body) where statusCode == 409 {
            if let locked = Self.lockedSwitch(kind: kind, body: body) { throw locked }
            throw MaxClientError.http(statusCode: statusCode, body: body)
        }
    }

    /// The refusal a 409 answer names, or nil when the body is not that detail.
    private static func lockedSwitch(kind: PushPreferenceKind, body: String) -> PushPreferenceLocked? {
        struct Envelope: Decodable {
            struct Detail: Decodable { let code: String; let kind: String? }
            let detail: Detail
        }
        guard
            let envelope = try? JSONDecoder().decode(Envelope.self, from: Data(body.utf8)),
            envelope.detail.code == PushLockReason.approvalWaiting.rawValue
        else { return nil }
        let named = envelope.detail.kind.flatMap(PushPreferenceKind.init(rawValue:)) ?? kind
        return PushPreferenceLocked(kind: named, reason: .approvalWaiting)
    }
}
