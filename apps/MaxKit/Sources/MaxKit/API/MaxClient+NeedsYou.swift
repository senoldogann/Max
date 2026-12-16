import Foundation

/// The Needs you list: `GET /v1/needs-you` (task 334).
///
/// The route sits behind the `needs_you` version feature and is listed in
/// `guarded-routes.json`: the method takes the engine's version answer and
/// sends nothing unless it lists the feature, so an engine that predates the
/// route is never probed with a 404 (task 526).
extension MaxClient {

    /// Everything waiting on the owner, oldest first, with its count. Throws
    /// `EngineCapabilityMissing` without a request when `engine` does not list
    /// `needs_you`.
    public func needsYou(engine: VersionOut) async throws -> NeedsYouList {
        try engine.require(.needsYou)
        return try await perform(.get, path: "v1/needs-you")
    }
}
