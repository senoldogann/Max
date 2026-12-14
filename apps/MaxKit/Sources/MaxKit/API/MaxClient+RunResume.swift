import Foundation

/// Resuming a cut-off run: `POST /v1/runs/{run_id}/resume`. Behind the
/// `run_resume` version feature, so the chat's Resume button never probes
/// an older engine with a 404 (task 346). The route is listed in
/// `guarded-routes.json`: this method takes the engine's version answer
/// and sends nothing unless it lists the feature (task 526).
extension MaxClient {

    /// Starts a new run that continues the cut-off run `id` in its own
    /// conversation, and returns it. maxd answers 201 with the new run,
    /// 404 for an unknown id, 409 with its reason when the run cannot be
    /// resumed (already resumed, another run active, a provider that
    /// cannot resume), and 503 while the engine is stopping. Throws
    /// `EngineCapabilityMissing` without a request when `engine` does
    /// not list `run_resume`.
    public func resumeRun(id: String, engine: VersionOut) async throws -> CreatedRun {
        try engine.require(.runResume)
        return try await perform(.post, path: "v1/runs/\(id)/resume")
    }
}
