import Foundation

/// The recent MEMORY.md changes: `GET /v1/memory-changes` (task 545).
///
/// The route sits behind the `memory_changes` version feature and is
/// listed in `guarded-routes.json`: the method takes the engine's
/// version answer and sends nothing unless it lists the feature, so an
/// engine that predates the route is never probed with a 404 (task 526).
extension MaxClient {

    /// One page of committed MEMORY.md changes, newest first. `before`
    /// pages backwards from a row id; the engine caps `limit` at 200.
    /// Throws `EngineCapabilityMissing` without a request when `engine`
    /// does not list `memory_changes`.
    public func memoryChanges(
        limit: Int, before: Int?, engine: VersionOut
    ) async throws -> MemoryChangesPage {
        try engine.require(.memoryChanges)
        var query = [URLQueryItem(name: "limit", value: String(limit))]
        if let before {
            query.append(URLQueryItem(name: "before", value: String(before)))
        }
        return try await perform(.get, path: "v1/memory-changes", query: query)
    }
}
