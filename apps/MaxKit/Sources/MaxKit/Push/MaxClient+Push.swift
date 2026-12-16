import Foundation

private struct PushTokenRequest: Encodable {
    var token: String
    var environment: String
}

/// The push-token route of the engine contract: `PUT /v1/devices/me/push-token`
/// stores the calling device's token on its own row and answers 204.
extension MaxClient {

    /// Stores this device's APNs token on its device row, replacing any
    /// earlier one. The route answers 204 with no body; a 404 means the
    /// device is no longer active and a 422 that the token is not hex.
    public func registerPushToken(
        hexToken: String, environment: PushEnvironment
    ) async throws {
        try await performVoid(
            .put,
            path: "v1/devices/me/push-token",
            body: PushTokenRequest(token: hexToken, environment: environment.rawValue)
        )
    }

    /// Stores this device's Live Activity push-to-start token (204).
    public func registerLiveActivityStartToken(
        hexToken: String, environment: PushEnvironment, engine: VersionOut
    ) async throws {
        try engine.require(.liveActivity)
        try await performVoid(
            .put, path: "v1/devices/me/live-activity-start-token",
            body: PushTokenRequest(token: hexToken, environment: environment.rawValue)
        )
    }

    /// Forgets the push-to-start token (activities switched off here).
    public func clearLiveActivityStartToken(engine: VersionOut) async throws {
        try engine.require(.liveActivity)
        try await performVoid(.delete, path: "v1/devices/me/live-activity-start-token")
    }

    /// Stores one activity's update token for its run; latest wins (204).
    public func registerLiveActivityToken(
        runID: String, hexToken: String, environment: PushEnvironment, engine: VersionOut
    ) async throws {
        try engine.require(.liveActivity)
        try await performVoid(
            .put, path: "v1/runs/\(runID)/live-activity-token",
            body: PushTokenRequest(token: hexToken, environment: environment.rawValue)
        )
    }
}
