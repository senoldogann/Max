import Foundation

/// `GET /v1/providers/{provider_id}/models` (task 629): the list a settings
/// model picker shows, behind the `provider_models` version feature and
/// listed in `guarded-routes.json`. An older engine throws
/// `EngineCapabilityMissing` before any request is built, so the pane keeps
/// its text field instead of probing a route the engine lacks.
extension MaxClient {

    /// The provider's models with their own effort levels and speed hints.
    /// `refresh` asks the engine to fetch the provider list again instead of
    /// answering from its cache.
    public func providerModels(
        providerID: String, refresh: Bool = false, engine: VersionOut
    ) async throws -> [ProviderModel] {
        try engine.require(.providerModels)
        let query = refresh ? [URLQueryItem(name: "refresh", value: "true")] : []
        return try await perform(
            .get, path: "v1/providers/\(providerID)/models", query: query
        )
    }
}
