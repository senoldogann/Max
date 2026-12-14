import Foundation

private struct SchedulerHoldRequest: Encodable {
    var paused: Bool
}

/// The scheduler-wide hold routes of the engine contract: `GET` and
/// `PUT /v1/schedules/hold`. Behind the `scheduler_hold` version feature,
/// so the app never probes them with a 404 (task 448 review, item 3).
extension MaxClient {

    /// The scheduler-wide hold: whether every schedule is paused at once.
    public func schedulerHold() async throws -> SchedulerHold {
        try await perform(.get, path: "v1/schedules/hold")
    }

    /// Pauses or resumes every schedule at once and returns the hold as
    /// maxd stored it. Individual schedules keep their own on/off state.
    public func setSchedulerHold(paused: Bool) async throws -> SchedulerHold {
        try await perform(
            .put, path: "v1/schedules/hold", body: SchedulerHoldRequest(paused: paused)
        )
    }
}
