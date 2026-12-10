import Foundation

private struct PushTokenRequest: Encodable {
    var token: String
    var environment: String
}

/// The push-token route of task 85's engine contract.
extension MaxClient {

    /// Stores this device's APNs token on its device row, replacing any
    /// earlier one. The route answers any 2xx; there is no body to read.
    public func registerPushToken(
        hexToken: String, environment: PushEnvironment
    ) async throws {
        var request = try authorizedRequest(
            method: .put, path: "v1/devices/me/push-token", query: []
        )
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(
            PushTokenRequest(token: hexToken, environment: environment.rawValue)
        )
        let (data, response) = try await session.data(for: request)
        try check(response: response, body: data)
    }
}
