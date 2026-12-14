import Foundation

/// The two engine-settings calls Mac Settings makes. A protocol so the
/// session is tested against a stand-in engine; `MaxClient` is the real one.
public protocol EngineSettingsAPI: Sendable {
    /// `GET /v1/settings`: the running values, their sources and any file problem.
    func engineSettings() async throws -> EngineSettingsSnapshot

    /// `PUT /v1/settings`: saves the changed keys. The engine then stops so
    /// launchd starts it again with the new values.
    func saveEngineSettings(_ request: EngineSettingsRequest) async throws -> EngineSettingsSaved
}

/// The settings routes of the engine contract. Only the Mac's own listener
/// serves them; a paired iPhone gets a 404.
extension MaxClient: EngineSettingsAPI {

    public func engineSettings() async throws -> EngineSettingsSnapshot {
        try await perform(.get, path: "v1/settings")
    }

    public func saveEngineSettings(
        _ request: EngineSettingsRequest
    ) async throws -> EngineSettingsSaved {
        try await perform(.put, path: "v1/settings", body: request)
    }
}
