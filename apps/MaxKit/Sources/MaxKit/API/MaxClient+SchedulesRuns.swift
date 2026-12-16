import Foundation

/// The per-schedule Run now and run history routes (task 541):
/// `POST /v1/schedules/{id}/run` and `GET /v1/schedules/{id}/runs`.
/// Both sit behind the `schedule_run_now` version feature and are listed
/// in `guarded-routes.json`, so neither is sent to an engine that does not
/// report it.
extension MaxClient {

    /// Runs one schedule once now. Answers the started run, or a queued
    /// request (`runID` nil) when the scheduled queue is full or the
    /// schedule already has a run in flight.
    public func runScheduleNow(id: String, engine: VersionOut) async throws -> ScheduleRunStart {
        try engine.require(.scheduleRunNow)
        return try await perform(.post, path: "v1/schedules/\(id)/run", query: [])
    }

    /// The schedule's runs, newest first, at most `limit` (1...100).
    public func scheduleRuns(
        id: String, limit: Int = 20, engine: VersionOut
    ) async throws -> [ScheduleRun] {
        try engine.require(.scheduleRunNow)
        return try await perform(
            .get, path: "v1/schedules/\(id)/runs",
            query: [URLQueryItem(name: "limit", value: String(limit))]
        )
    }
}
