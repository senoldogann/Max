import Foundation

/// The library listing: `GET /v1/library` (task 572).
///
/// The route sits behind the `library` version feature and is listed in
/// `guarded-routes.json`: the method takes the engine's version answer
/// and sends nothing unless it lists the feature, so an engine that
/// predates the route is never probed with a 404 (task 526).
extension MaxClient {

    /// The newest library items: the files the owner sent and the ones
    /// Max wrote. The engine caps `limit` at 200. Throws
    /// `EngineCapabilityMissing` without a request when `engine` does
    /// not list `library`.
    public func library(limit: Int, engine: VersionOut) async throws -> [LibraryEntry] {
        try engine.require(.library)
        return try await perform(
            .get,
            path: "v1/library",
            query: [URLQueryItem(name: "limit", value: String(limit))]
        )
    }
}
