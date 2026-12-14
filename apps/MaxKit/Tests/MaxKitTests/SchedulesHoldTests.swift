import Foundation
import XCTest
@testable import MaxKit

/// The Schedules screen's pause-all switch rides along with the list behind
/// the engine's `scheduler_hold` version feature: an engine that does not
/// list it gets no hold request and shows no switch, a working hold shows
/// what the engine stored and writes a change back, and a hold that fails
/// has its own reason instead of the list's (task 448 review, item 3).
@MainActor
final class SchedulesHoldTests: XCTestCase {

    /// An engine before the hold route lists no `scheduler_hold`: the rows
    /// still show, the app sends no hold request, and the screen shows no
    /// error. It never learns the route is missing from a 404.
    func testAnEngineWithoutTheHoldFeatureHidesTheSwitchAndSendsNoRequest() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = SchedulesSession(client: client)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/schedules", body: "[]")
        try await answer(requests, "GET /v1/version", body: Self.versionJSON(features: ["message_edit"]))
        await load.value

        XCTAssertFalse(session.engineHasSchedulerHold)
        XCTAssertNil(session.holdPaused)
        XCTAssertNil(session.holdFailure)
        XCTAssertNil(session.failure)
        XCTAssertFalse(requests.hasArrived("GET /v1/schedules/hold"), "the app probed the hold route")
        XCTAssertFalse(session.isLoading)
    }

    /// A hold the engine stores shows as a paused switch, and flipping it
    /// back sends the PUT and takes the engine's answer.
    func testTheHoldReadsAndWritesTheSwitch() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = SchedulesSession(client: client)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/schedules", body: "[]")
        try await answer(
            requests, "GET /v1/version", body: Self.versionJSON(features: ["scheduler_hold"])
        )
        try await answer(requests, "GET /v1/schedules/hold", body: Self.holdJSON(paused: true))
        await load.value
        XCTAssertTrue(session.engineHasSchedulerHold)
        XCTAssertEqual(session.holdPaused, true)

        let change = Task { await session.setHoldPaused(false) }
        try await answer(requests, "PUT /v1/schedules/hold", body: Self.holdJSON(paused: false))
        await change.value

        XCTAssertEqual(session.holdPaused, false)
        XCTAssertFalse(session.isHoldChanging)
        XCTAssertNil(session.holdFailure)
        XCTAssertNil(session.failure)
    }

    /// A hold read that fails leaves the switch unknown, never at its old
    /// value, and names its own reason: the list's failure stays empty.
    func testAFailedHoldReadLeavesTheSwitchUnknown() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = SchedulesSession(client: client)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/schedules", body: "[]")
        try await answer(
            requests, "GET /v1/version", body: Self.versionJSON(features: ["scheduler_hold"])
        )
        try await answer(
            requests, "GET /v1/schedules/hold", status: 500,
            body: #"{"detail":"store unavailable"}"#
        )
        await load.value

        XCTAssertNil(session.holdPaused)
        XCTAssertNotNil(session.holdFailure)
        XCTAssertNil(session.failure, "a hold failure landed on the list")
    }

    /// A hold write that fails keeps the stored value and its reason on the
    /// hold, and never clears a list error the owner is reading.
    func testAFailedHoldWriteKeepsTheListError() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = SchedulesSession(client: client)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/schedules", body: "[\(Self.scheduleJSON)]")
        try await answer(
            requests, "GET /v1/version", body: Self.versionJSON(features: ["scheduler_hold"])
        )
        try await answer(requests, "GET /v1/schedules/hold", body: Self.holdJSON(paused: false))
        await load.value
        XCTAssertEqual(session.holdPaused, false)

        // A row switch fails first: that is the list's own error.
        let schedule = try XCTUnwrap(session.schedules.first)
        let toggle = Task { await session.setEnabled(schedule, enabled: false) }
        try await answer(
            requests, "PATCH /v1/schedules/\(schedule.id)", status: 500,
            body: #"{"detail":"busy"}"#
        )
        await toggle.value
        let listError = try XCTUnwrap(session.failure)

        let change = Task { await session.setHoldPaused(true) }
        try await answer(
            requests, "PUT /v1/schedules/hold", status: 500,
            body: #"{"detail":"store unavailable"}"#
        )
        await change.value

        XCTAssertEqual(session.failure, listError, "the hold cleared the list's error")
        XCTAssertEqual(session.holdPaused, false, "a failed write left the switch where it was")
        XCTAssertNotNil(session.holdFailure)
        XCTAssertFalse(session.isHoldChanging)
    }

    /// Answers the next request with this key, failing the test when the
    /// client never sent it.
    private func answer(
        _ requests: HeldRequests, _ key: String, status: Int = 200, body: String
    ) async throws {
        guard let request = await requests.next(key) else {
            XCTFail("no \(key) arrived")
            throw HoldTestFailure.missingRequest
        }
        request.answer(status: status, body: body)
    }

    private enum HoldTestFailure: Error {
        case missingRequest
    }

    /// One enabled cron schedule, as the list answers it.
    private static let scheduleJSON = """
        {"id":"s1","goal_id":null,"prompt":"Morning summary","kind":"cron",
         "cron":"30 8 * * *","run_at":null,"timezone":"Europe/Helsinki",
         "needs_desktop":false,"approval_mode":"ask_risky",
         "provider":"claude-subscription","enabled":true,"last_slot":null,
         "created_at":"2026-12-10T03:30:15Z"}
        """

    private static func versionJSON(features: [String]) -> String {
        let listed = features.map { "\"\($0)\"" }.joined(separator: ",")
        return """
            {"api_version":3,"engine_version":"0.1.0","chat_queue":true,"features":[\(listed)]}
            """
    }

    private static func holdJSON(paused: Bool) -> String {
        """
        {"paused":\(paused),"updated_at":"2026-12-13T09:00:00Z"}
        """
    }
}
